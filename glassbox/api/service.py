"""GlassBox service: one object that owns the engine, the learning loop and the audit ledger.

The FastAPI app (``glassbox.api.main``) and the Streamlit UI both talk to this,
so behaviour is identical whichever front end a reviewer uses.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pandas as pd

from glassbox.decision.engine import DecisionEngine
from glassbox.evidence.builder import build_evidence
from glassbox.evidence.registry import SourceTrustRegistry
from glassbox.graph.builder import build_graph, influence_paths, to_json
from glassbox.learning.loop import LearningLoop
from glassbox.model.risk import RiskModel
from glassbox.narrator.narrator import narrate
from glassbox.outcomes.comparator import Outcome
from glassbox.outcomes.simulator import OutcomeSimulator
from glassbox.trace.schema import DecisionTrace
from glassbox.trace.store import AuditLedger

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LEDGER = ROOT / "artifacts" / "ledger.db"
REPLAY_SUMMARY = ROOT / "artifacts" / "replay" / "summary.json"
CONFIG_KEYS = {"approve_max_risk", "reject_min_risk", "min_auto_confidence"}


class NotFound(KeyError):
    pass


class GlassBoxService:
    def __init__(self, model: RiskModel, applications: pd.DataFrame, records: dict[str, list[dict[str, Any]]],
                 truth: pd.DataFrame | None = None, ledger: AuditLedger | None = None,
                 registry: SourceTrustRegistry | None = None, seed: int = 7):
        self.engine = DecisionEngine(model, registry or SourceTrustRegistry())
        self.ledger = ledger or AuditLedger(":memory:")
        self.loop = LearningLoop(self.engine, self.ledger)
        self.apps = applications.set_index("application_id", drop=False)
        self.records = records
        self.simulator = OutcomeSimulator(truth, seed=seed) if truth is not None else None
        self._adhoc: dict[str, tuple[dict[str, Any], list[dict[str, Any]]]] = {}   # app_id -> submitted inputs

    # ------------------------------------------------------------- factory
    @classmethod
    def from_artifacts(cls, ledger_path: str | Path | None = None) -> "GlassBoxService":
        from glassbox.model.train import MODEL_PATH
        from glassbox.world.loader import load_applications, load_ground_truth, load_source_records
        ledger = AuditLedger(ledger_path or os.environ.get("GLASSBOX_LEDGER", DEFAULT_LEDGER))
        return cls(RiskModel.load(MODEL_PATH), load_applications(), load_source_records(), load_ground_truth(),
                   ledger)

    # ------------------------------------------------------------- inputs
    def list_applications(self, limit: int = 20, offset: int = 0, product: str | None = None) -> list[dict]:
        df = self.apps[self.apps["split"] == "live"]
        if product:
            df = df[df["product"] == product.upper()]
        cols = ["application_id", "application_date", "product", "requested_amount", "tenure_months"]
        return df[cols].iloc[offset:offset + limit].to_dict("records")

    def inputs_for(self, application_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        if application_id in self._adhoc:
            return self._adhoc[application_id]
        if application_id not in self.apps.index:
            raise NotFound(f"unknown application {application_id}")
        return self.apps.loc[application_id].to_dict(), self.records.get(application_id, [])

    # ------------------------------------------------------------- decisions
    def decide(self, application_id: str | None = None, application: dict[str, Any] | None = None,
               records: list[dict[str, Any]] | None = None, as_of: str | None = None) -> DecisionTrace:
        if application is not None:
            app, recs = application, records or []
            self._adhoc[app["application_id"]] = (app, recs)
        elif application_id:
            app, recs = self.inputs_for(application_id)
        else:
            raise ValueError("give an application_id or an application with its source records")
        trace = self.engine.decide(app, recs, as_of)
        # trace ids are content-derived (application, evidence date, every version): an identical re-run
        # reproduces the recorded decision instead of appending a duplicate
        if self.ledger.get_trace(trace.trace_id, with_outcome=False) is None:
            self.ledger.record_trace(trace)
            return trace
        return self.get_trace(trace.trace_id)

    def get_trace(self, trace_id: str) -> DecisionTrace:
        tr = self.ledger.get_trace(trace_id)
        if tr is None:
            raise NotFound(f"unknown trace {trace_id}")
        return tr

    def narrative(self, trace_id: str, use_llm: bool | None = None) -> dict[str, Any]:
        return narrate(self.get_trace(trace_id), use_llm)

    def graph(self, trace_id: str) -> tuple[DecisionTrace, Any]:
        tr = self.get_trace(trace_id)
        out = self.ledger.get_outcome(trace_id)
        g = build_graph(tr, out, (out or {}).get("attribution"))
        return tr, g

    def graph_json(self, trace_id: str) -> dict[str, Any]:
        _, g = self.graph(trace_id)
        return {"graph": to_json(g), "influence_paths": influence_paths(g)}

    def what_if(self, trace_id: str, overrides: dict[str, Any] | None = None, waivers: list[str] | None = None,
                config: dict[str, float] | None = None) -> dict[str, Any]:
        """Re-run the engine with evidence closed, rules waived or thresholds moved. Never written to the ledger."""
        tr = self.get_trace(trace_id)
        app, recs = self.inputs_for(tr.application_id)
        bad = set(config or {}) - CONFIG_KEYS
        if bad:
            raise ValueError(f"only {sorted(CONFIG_KEYS)} can be changed in a what-if, not {sorted(bad)}")
        engine = self.engine.with_config(**config) if config else self.engine
        ev = build_evidence(app, recs, engine.registry, tr.decided_at[:10])
        res = engine.evaluate(app, ev, overrides or None, waivers=set(waivers or []))
        return {"trace_id": trace_id, "hypothetical": True,
                "changes": {"overrides": overrides or {}, "waivers": waivers or [], "config": config or {}},
                "original": {"verdict": tr.decision.verdict.value, "risk": tr.uncertainty.risk,
                             "decision_confidence": tr.decision.decision_confidence},
                "what_if": {"verdict": res.verdict.value, "automated_verdict": res.automated_verdict.value,
                            "risk": round(float(res.risk["risk"]), 4), "decision_confidence": round(res.confidence, 4),
                            "rationale": res.rationale, "conditions": res.conditions,
                            "counter_offer_amount": res.counter_offer_amount},
                "verdict_changed": res.verdict != tr.decision.verdict}

    # ------------------------------------------------------------- outcomes
    def record_outcome(self, trace_id: str, bad_6m: bool | None = None, final_action: str | None = None,
                       observed_at: str | None = None, findings: dict[str, Any] | None = None) -> dict[str, Any]:
        tr = self.get_trace(trace_id)
        if self.ledger.get_outcome(trace_id):
            raise ValueError(f"an outcome is already recorded for {trace_id}; the ledger is append-only")
        if bad_6m is None:
            if self.simulator is None or tr.application_id not in self.simulator.truth.index:
                raise ValueError("no outcome given and none can be simulated for this application")
            outcome = self.simulator.observe(tr)
        else:
            action = final_action or ("BOOKED" if tr.decision.verdict.extends_credit else "DECLINED")
            outcome = Outcome(
                trace_id=trace_id, application_id=tr.application_id,
                observed_at=observed_at or tr.decided_at, final_action=action,
                observation="BOOKED_LOAN" if action == "BOOKED" else "SHADOW_BUREAU",
                final_decision_by="ENGINE" if tr.decision.verdict == tr.decision.automated_verdict else "HUMAN",
                bad_6m=bad_6m, label="WENT_BAD" if bad_6m else "REPAID",
                investigated=findings is not None, findings=findings)
        app, recs = self.inputs_for(tr.application_id)
        cmp, attribution = self.loop.process_outcome(app, recs, tr, outcome)
        return {"outcome": outcome.model_dump(mode="json"), "comparison": cmp.model_dump(mode="json"),
                "attribution": attribution}

    # ------------------------------------------------------------- learning
    def learning_update(self, as_of: str | None = None) -> dict[str, Any]:
        as_of = as_of or pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d")
        return self.loop.update(as_of)

    def learning_metrics(self) -> dict[str, Any]:
        cmps = self.loop.comparisons
        judged = [c for c in cmps if c.automated_correct is not None]
        live = {
            "outcomes_received": len(cmps),
            "automated_accuracy": round(sum(c.automated_correct for c in judged) / len(judged), 4) if judged else None,
            "overconfident_errors": sum(c.overconfident for c in cmps),
            "attributions": len(self.loop.attributions),
            "learning_updates": self.loop.n_updates,
            "confidence_model": self.engine.confidence_model.version if self.engine.confidence_model
            else "structural-v1",
            "segment_overlay": self.loop.segments.stats(),
            "source_trust": self.engine.registry.snapshot(),
            "policy_recommendations": self.loop.policy_recommendations(),
        }
        replay = json.loads(REPLAY_SUMMARY.read_text()) if REPLAY_SUMMARY.exists() else None
        return {"live": live, "replay": {k: replay[k] for k in ("headline", "regime_shifts") if k in replay}
                if replay else None}

    # ------------------------------------------------------------- audit
    def verify(self) -> dict[str, Any]:
        return self.ledger.verify_chain()
