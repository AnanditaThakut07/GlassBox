"""The learning loop: outcomes in, better future decisions out.

``process_outcome`` (per outcome as it arrives)
    compare predicted vs actual -> attribute errors -> append OUTCOME to the
    ledger -> buffer evidence for learning

``update`` (periodically, e.g. month end)
    1. source trust: Bayesian update of every audited provider claim,
       inverse-probability weighted (defaults are always investigated,
       performing loans only via a 10 % QC sample), plus slow forgetting
    2. segment recalibration from observed outcomes
    3. learned decision confidence retrained on all observed decisions
    4. append a LEARNING entry (what changed and why) to the ledger
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import pandas as pd

from glassbox.attribution.counterfactual import Attributor, segment_key
from glassbox.confidence.meta_model import LearnedConfidence
from glassbox.confidence.segments import SegmentCalibrator
from glassbox.decision.engine import DecisionEngine
from glassbox.outcomes.comparator import Comparison, Outcome, compare
from glassbox.outcomes.investigation import QC_AUDIT_RATE, VALUATION_AUDIT_RATE
from glassbox.trace.schema import DecisionTrace
from glassbox.trace.store import AuditLedger

TRUST_DECAY = 0.97      # per update: old evidence slowly loses weight so trust can follow regime shifts


class LearningLoop:
    def __init__(self, engine: DecisionEngine, ledger: AuditLedger | None = None,
                 learn_trust: bool = True, learn_confidence: bool = True, learn_segments: bool = True):
        self.engine = engine
        self.ledger = ledger
        self.learn_trust, self.learn_confidence, self.learn_segments = learn_trust, learn_confidence, learn_segments
        self.attributor = Attributor(engine)
        self.confidence = LearnedConfidence()
        self.segments = SegmentCalibrator()
        self.examples: list[dict[str, Any]] = []        # (confidence inputs, correct, decided_at)
        self.pending_audits: list[dict[str, Any]] = []
        self.attributions: list[dict[str, Any]] = []
        self.comparisons: list[Comparison] = []
        self.n_updates = 0

    # ------------------------------------------------------------ per outcome
    def process_outcome(self, app: dict[str, Any], records: list[dict[str, Any]], trace: DecisionTrace,
                        outcome: Outcome) -> tuple[Comparison, dict[str, Any] | None]:
        cmp = compare(trace, outcome)
        self.comparisons.append(cmp)
        attribution = None
        if cmp.automated_correct is not None:
            self.examples.append({"meta": trace.uncertainty.confidence_inputs, "correct": cmp.automated_correct,
                                  "decided_at": trace.decided_at})
            if cmp.automated_correct is False:
                attribution = self.attributor.attribute(app, records, trace, outcome, cmp, self.segments.stats())
                if attribution:
                    self.attributions.append(attribution)
        if outcome.final_action == "BOOKED" and outcome.bad_6m is not None:
            raw = (trace.uncertainty.learned_adjustment or {}).get("risk_overlay", {}).get("raw_risk",
                                                                                          trace.uncertainty.risk)
            self.segments.observe(segment_key(trace), float(raw), bool(outcome.bad_6m))
        if outcome.investigated and attribution is None and outcome.findings:
            from glassbox.outcomes.investigation import audit_provider_claims
            employment = next((rf.value for rf in trace.resolved_fields if rf.field == "employment_type"), None)
            audit = audit_provider_claims(records, outcome.findings, employment)
        else:
            audit = attribution["provider_audit"] if attribution else []
        if audit:
            # inverse-probability weights: defaults are always reviewed; a performing loan's documents are
            # checked only by the QC sample, its valuation by the QC sample or a desk re-valuation
            weight = 1.0 if outcome.bad_6m else 1.0 / QC_AUDIT_RATE
            val_weight = 1.0 if outcome.bad_6m else 1.0 / VALUATION_AUDIT_RATE
            self.pending_audits.append({"audit": audit, "weight": weight, "valuation_weight": val_weight,
                                        "at": outcome.observed_at, "trace_id": trace.trace_id})
        if self.ledger is not None:
            self.ledger.record_outcome(trace.trace_id, {
                **outcome.model_dump(mode="json"), "comparison": cmp.model_dump(mode="json"),
                "attribution": attribution}, trace.application_id, outcome.observed_at)
        return cmp, attribution

    def policy_recommendations(self, min_cases: int = 20) -> list[dict[str, Any]]:
        """Rules/thresholds that the attributions repeatedly blame. Never auto-applied:
        changing credit policy is a human governance decision."""
        by_node: dict[str, dict[str, Any]] = defaultdict(lambda: {"blame": 0.0, "cases": 0, "examples": []})
        for at in self.attributions:
            for b in at["blame"]:
                if b["cause"] in ("POLICY_TOO_STRICT", "THRESHOLD_GAP"):
                    n = by_node[b["node"]]
                    n["blame"] += b["share"]
                    n["cases"] += 1
                    n["cause"] = b["cause"]
                    if len(n["examples"]) < 3:
                        n["examples"].append(at["trace_id"])
        recs = []
        for node, n in sorted(by_node.items(), key=lambda kv: -kv[1]["blame"]):
            if n["cases"] < min_cases:
                continue
            if n["cause"] == "POLICY_TOO_STRICT":
                text = (f"declined {n['cases']} applicants the risk model rated within appetite who were later "
                        f"observed repaying; review the threshold or add a compensating-evidence path")
            elif node.endswith("approve_max_risk"):
                text = f"{n['cases']} bad loans would have been avoided with a tighter approval threshold"
            else:
                text = f"{n['cases']} good applicants would have been approved with a looser decline threshold"
            recs.append({"rule": node, "cause": n["cause"], "cases": n["cases"],
                         "blame": round(n["blame"], 1), "recommendation": text,
                         "example_traces": n["examples"], "status": "PENDING_HUMAN_APPROVAL"})
        return recs

    # ------------------------------------------------------------- persistence
    def state(self) -> dict[str, Any]:
        """Everything learned so far, so a restarted service carries on where it stopped."""
        seg = self.segments
        return {"registry": self.engine.registry.to_dict(), "confidence": self.confidence,
                "segments": {"obs": {k: list(v) for k, v in seg.obs.items()}, "shifts": seg.shifts,
                             "version": seg.version, "history": seg.history},
                "examples": self.examples, "pending_audits": self.pending_audits,
                "attributions": self.attributions,
                "comparisons": [c.model_dump(mode="json") for c in self.comparisons],
                "n_updates": self.n_updates}

    def load_state(self, st: dict[str, Any]) -> None:
        from glassbox.evidence.registry import SourceTrustRegistry
        self.engine.registry = SourceTrustRegistry.from_dict(st["registry"])
        self.confidence = st["confidence"]
        seg = self.segments
        for k, rows in st["segments"]["obs"].items():
            seg.obs[k].extend(tuple(r) for r in rows)
        seg.shifts, seg.version, seg.history = (st["segments"]["shifts"], st["segments"]["version"],
                                                st["segments"]["history"])
        self.examples, self.pending_audits = st["examples"], st["pending_audits"]
        self.attributions = st["attributions"]
        self.comparisons = [Comparison.model_validate(c) for c in st["comparisons"]]
        self.n_updates = st["n_updates"]
        if self.learn_confidence and self.confidence.is_trained:
            self.engine.confidence_model = self.confidence
        if self.learn_segments and seg.shifts:
            self.engine.risk_overlay = seg

    # ------------------------------------------------------------- periodic
    def update(self, as_of: str) -> dict[str, Any]:
        self.n_updates += 1
        uid = f"U{self.n_updates:03d}"
        reg = self.engine.registry
        before = reg.snapshot()
        summary: dict[str, Any] = {"update_id": uid, "as_of": as_of}

        if self.learn_trust:
            reg.decay(TRUST_DECAY)
            # Self-normalised (Hajek) inverse-probability weighting: the weights correct the *share* of
            # correct claims for how files were sampled (defaults always audited, performing loans only
            # via a 10% QC sample), but the update counts only as many observations as audits actually
            # happened, so one up-weighted QC finding cannot pose as ten files of evidence.
            per_provider: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0, 0])
            for item in self.pending_audits:
                by_prov: dict[str, bool] = {}
                valuer: dict[str, bool] = {}
                for claim in item["audit"]:
                    p = claim["provider"]
                    by_prov[p] = by_prov.get(p, True) and claim["correct"]
                    valuer[p] = valuer.get(p, True) and claim.get("field") == "property_value"
                for p, ok in by_prov.items():
                    w = item.get("valuation_weight", item["weight"]) if valuer[p] else item["weight"]
                    per_provider[p][0 if ok else 1] += w
                    per_provider[p][2] += 1
            for p, (w_ok, w_bad, n) in per_provider.items():
                share = w_ok / (w_ok + w_bad)
                reg.update(p, True, weight=n * share, reason=f"{n} investigation audit(s), IPW share correct", at=as_of)
                reg.update(p, False, weight=n * (1 - share), reason=f"{n} investigation audit(s), IPW share wrong", at=as_of)
            after = reg.snapshot()
            summary["trust_changes"] = {
                p: {"before": before[p]["reliability"], "after": after[p]["reliability"],
                    "evidence_for": round(v[0], 1), "evidence_against": round(v[1], 1), "audits": v[2]}
                for p, v in per_provider.items()}
            self.pending_audits = []

        if self.learn_segments:
            summary["segment_shifts"] = self.segments.refit(uid, as_of)
            summary["segment_stats"] = self.segments.stats()
            self.engine.risk_overlay = self.segments if self.segments.shifts else None

        if self.learn_confidence and self.examples:
            now = pd.Timestamp(as_of)
            ages = [(now - pd.Timestamp(e["decided_at"])).days / 30.4 for e in self.examples]
            self.confidence.fit([e["meta"] for e in self.examples], [e["correct"] for e in self.examples],
                                ages, uid, floor=self.engine.config["min_auto_confidence"])
            if self.confidence.is_trained:
                self.engine.confidence_model = self.confidence
            summary["confidence_model"] = {"version": self.confidence.version, "n_train": self.confidence.n_train,
                                           "top_coefficients": dict(sorted(self.confidence.coefficients.items(),
                                                                           key=lambda kv: -abs(kv[1]))[:6]),
                                           "automation_guard": getattr(self.confidence, "unlock", {})}
        summary["policy_recommendations"] = self.policy_recommendations()
        if self.ledger is not None:
            self.ledger.record_learning(uid, summary, as_of)
        return summary
