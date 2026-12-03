"""GlassBox service: one object that owns the engine, the learning loop and the audit ledger.

The FastAPI app (``glassbox.api.main``) wraps it, and the website, the seeder and the tests all go
through it, so behaviour is identical everywhere.
"""

from __future__ import annotations

import json
import os
import threading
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
SITE_DIR = ROOT / "artifacts" / "site"
DEFAULT_LEDGER = SITE_DIR / "ledger.db"
REPLAY_BUNDLE = ROOT / "docs" / "replay"          # committed copy of the 18-month replay results
MAX_ADHOC = 2000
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
        self._truth: dict[str, dict[str, Any]] = {}   # app_id -> what an investigation would find (built applicants)
        self.lock = threading.RLock()
        self._learned_at = 0
        self.state_path: Path | None = None
        from glassbox.trace.signing import CheckpointSigner
        self.signer = CheckpointSigner()

    # ------------------------------------------------------------- factory
    @classmethod
    def from_artifacts(cls, ledger_path: str | Path | None = None, load_state: bool = True) -> "GlassBoxService":
        import joblib

        from glassbox.model.train import MODEL_PATH
        from glassbox.world.loader import load_applications, load_ground_truth, load_source_records
        path = Path(ledger_path or os.environ.get("GLASSBOX_LEDGER", DEFAULT_LEDGER))
        apps = load_applications(split="live")          # serving needs only the live stream, not training history
        ids = set(apps["application_id"])
        svc = cls(RiskModel.load(MODEL_PATH), apps, load_source_records(ids=ids), load_ground_truth(ids=ids),
                  AuditLedger(path))
        svc.state_path = path.parent / "learning_state.joblib"
        if load_state and svc.state_path.exists():
            svc.loop.load_state(joblib.load(svc.state_path))
            svc._learned_at = len(svc.loop.comparisons)
        return svc

    def save_state(self) -> None:
        if self.state_path is not None:
            import joblib
            joblib.dump(self.loop.state(), self.state_path)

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
            if len(self._adhoc) >= MAX_ADHOC:
                self._adhoc.pop(next(iter(self._adhoc)))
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

    def preview(self, application: dict[str, Any], records: list[dict[str, Any]]) -> DecisionTrace:
        """Decide without recording: for live, interactive exploration. Nothing is written to the ledger."""
        return self.engine.decide(application, records)

    def get_trace(self, trace_id: str) -> DecisionTrace:
        tr = self.ledger.get_trace(trace_id)
        if tr is None:
            raise NotFound(f"unknown trace {trace_id}")
        return tr

    def guard_demo(self, trace_id: str) -> dict[str, Any]:
        from glassbox.narrator.narrator import guard_demo
        return guard_demo(self.get_trace(trace_id))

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
    def register_truth(self, application_id: str, findings: dict[str, Any]) -> None:
        if len(self._truth) >= MAX_ADHOC:
            self._truth.pop(next(iter(self._truth)))
        self._truth[application_id] = findings

    def investigation(self, trace_id: str) -> dict[str, Any]:
        """Preview what re-verifying this file would find, and which providers it would catch out."""
        from glassbox.outcomes.investigation import audit_provider_claims
        tr = self.get_trace(trace_id)
        findings = self._truth.get(tr.application_id)
        if findings is None and self.simulator is not None and tr.application_id in self.simulator.truth.index:
            from glassbox.outcomes.investigation import findings_from_truth
            findings = findings_from_truth(self.simulator.truth.loc[tr.application_id].to_dict())
        if findings is None:
            return {"available": False, "findings": None, "audit": []}
        _, recs = self.inputs_for(tr.application_id)
        emp = next((rf.value for rf in tr.resolved_fields if rf.field == "employment_type"), None)
        return {"available": True, "findings": findings, "audit": audit_provider_claims(recs, findings, emp)}

    def record_outcome(self, trace_id: str, bad_6m: bool | None = None, final_action: str | None = None,
                       observed_at: str | None = None, findings: dict[str, Any] | None = None,
                       investigate: bool = False) -> dict[str, Any]:
        tr = self.get_trace(trace_id)
        if findings is None and investigate:
            findings = self.investigation(trace_id)["findings"]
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
                investigated=findings is not None, findings=findings,
                review=("EARLY_DEFAULT_REVIEW" if bad_6m else "QC_AUDIT") if findings is not None else None)
        app, recs = self.inputs_for(tr.application_id)
        cmp, attribution = self.loop.process_outcome(app, recs, tr, outcome)
        return {"outcome": outcome.model_dump(mode="json"), "comparison": cmp.model_dump(mode="json"),
                "attribution": attribution}

    # ------------------------------------------------------------- learning
    def learning_update(self, as_of: str | None = None) -> dict[str, Any]:
        as_of = as_of or pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d")
        seen = len(self.loop.comparisons)
        if self.loop.n_updates and seen == self._learned_at:
            # nothing new to learn from: don't let repeated clicks decay trust or churn versions
            return {"update_id": None, "skipped": "no new outcomes since the last learning update",
                    "outcomes_received": seen}
        summary = self.loop.update(as_of)
        self._learned_at = seen
        self.save_state()
        return summary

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
            "automation_guard": getattr(self.loop.confidence, "unlock", {}),
            "automation_floor": self.engine.config["min_auto_confidence"],
        }
        summary = self.replay_bundle().get("summary")
        return {"live": live, "replay": {k: summary[k] for k in ("headline", "regime_shifts") if k in summary}
                if summary else None}

    @staticmethod
    def replay_bundle() -> dict[str, Any]:
        """The 18-month static-vs-learning replay results, for the website's learning page."""
        d = REPLAY_BUNDLE
        if not (d / "summary.json").exists():
            return {}
        out: dict[str, Any] = {"summary": json.loads((d / "summary.json").read_text())}
        for name in ("cohort_metrics", "trust_path_learning", "true_reliability", "reliability"):
            f = d / f"{name}.csv"
            if f.exists():
                out[name] = json.loads(pd.read_csv(f).to_json(orient="records"))
        return out

    def demo_cases(self) -> list[dict[str, Any]]:
        f = (self.state_path.parent if self.state_path else SITE_DIR) / "demo_cases.json"
        cases = json.loads(f.read_text()) if f.exists() else []
        for c in cases:   # the verdict as recorded, so the site can label each case
            row = self.ledger.conn.execute(
                "SELECT json_extract(payload,'$.decision.verdict') FROM ledger WHERE entry_type='TRACE' AND ref_id=?",
                (c.get("trace_id"),)).fetchone()
            c["verdict"] = row[0] if row else None
        return cases

    def stats(self) -> dict[str, Any]:
        rows = self.ledger.conn.execute(
            "SELECT json_extract(payload,'$.decision.verdict'), COUNT(*) FROM ledger WHERE entry_type='TRACE' "
            "GROUP BY 1").fetchall()
        return {"verdicts": dict(rows), "traces": self.ledger.count("TRACE"),
                "outcomes": self.ledger.count("OUTCOME"), "learning_updates": self.ledger.count("LEARNING")}

    def decision_field(self) -> dict[str, Any]:
        """All decisions as compact rows, indexed into small vocabularies to keep the payload light."""
        rows = self.ledger.decision_field()
        verdicts = sorted({r[1] for r in rows if r[1]})
        outcomes = sorted({r[4] for r in rows if r[4]})
        causes = sorted({r[5] for r in rows if r[5]})
        idx = lambda vocab, v: vocab.index(v) if v in vocab else -1  # noqa: E731
        return {"verdicts": verdicts, "outcomes": outcomes, "causes": causes,
                "columns": ["trace_id", "verdict", "risk", "confidence", "outcome", "cause"],
                "rows": [[t, idx(verdicts, v), round(r or 0, 4), round(c or 0, 4), idx(outcomes, o), idx(causes, k)]
                         for t, v, r, c, o, k in rows]}

    def tamper_demo(self, seq: int | None = None) -> dict[str, Any]:
        """Copy the ledger into memory, silently edit one decision, and show verification catching it.
        The real ledger is never touched."""
        import sqlite3
        mem = sqlite3.connect(":memory:")
        self.ledger.conn.backup(mem)
        if seq is None:
            seq = mem.execute("SELECT seq FROM ledger WHERE entry_type='TRACE' ORDER BY seq LIMIT 1 OFFSET "
                              "(SELECT COUNT(*)/2 FROM ledger WHERE entry_type='TRACE')").fetchone()[0]
        row = mem.execute("SELECT ref_id, json_extract(payload,'$.decision.verdict') FROM ledger WHERE seq=?",
                          (seq,)).fetchone()
        if row is None:
            raise NotFound(f"no ledger entry {seq}")
        new = "APPROVE" if row[1] != "APPROVE" else "REJECT"
        mem.execute("UPDATE ledger SET payload = json_set(payload, '$.decision.verdict', ?) WHERE seq=?", (new, seq))
        copy = AuditLedger.__new__(AuditLedger)
        copy.path, copy.conn = ":memory:", mem
        result = copy.verify_chain()
        mem.close()
        return {"tampered_seq": seq, "trace_id": row[0], "changed": {"verdict": [row[1], new]},
                "verification_of_tampered_copy": result, "real_ledger": self.verify()}

    # ------------------------------------------------------------- audit
    def verify(self) -> dict[str, Any]:
        return self.ledger.verify_chain()

    def checkpoint(self) -> dict[str, Any]:
        """A signed statement of the current chain head (see glassbox.trace.signing)."""
        return self.signer.checkpoint(self.verify())

    def proof(self, trace_id: str) -> dict[str, Any]:
        """Everything needed to check one decision independently: its raw ledger rows (the exact hashed
        text), how each hash is computed, and a signed checkpoint of the head it belongs to."""
        rows = self.ledger.entries_for(trace_id)
        if not rows:
            raise NotFound(f"unknown trace {trace_id}")
        from glassbox.trace.store import chain_hash
        for r in rows:
            r["recomputed_hash"] = chain_hash(r["prev_hash"], r["payload"])
            r["hash_ok"] = r["recomputed_hash"] == r["hash"]
        return {"format": "glassbox.proof/v1", "trace_id": trace_id,
                "hash_rule": "hash = SHA-256(prev_hash + payload), payload = the exact UTF-8 text below",
                "entries": rows, "checkpoint": self.checkpoint(),
                "verify_whole_chain": "GET /audit/export streams every entry; scripts/verify_ledger.py checks it offline"}
