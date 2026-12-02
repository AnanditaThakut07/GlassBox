"""Error attribution by counterfactual replay.

When the engine's own call turned out wrong, we ask: *which ingredient, had
it been different, would have made the call right?* Each candidate cause is an
intervention on the original inputs, and the full decision pipeline is re-run:

* SOURCE_ERROR         – a provider's claims replaced by investigation findings
* MISSING_EVIDENCE     – an unavailable source filled in with the findings
* CONFLICT_MISRESOLVED – a disagreement resolved the other way
* POLICY_TOO_STRICT    – one failing policy rule waived
* THRESHOLD_GAP        – the risk-appetite threshold moved
* MODEL_MISCALIBRATION – evidence fully corrected and still wrong, in a
                         segment where outcomes run well above predictions
* IRREDUCIBLE_RISK     – evidence fully corrected and still wrong, with no
                         sign of miscalibration (a genuinely unlucky case)

Interventions that flip the decision share the blame, weighted by how far
each one moved the risk score. Every blame item names the evidence-graph node
it lands on, so the graph can highlight it.
"""

from __future__ import annotations

from typing import Any, Callable

from glassbox.decision.engine import DecisionEngine, Evaluation
from glassbox.evidence.builder import build_evidence
from glassbox.outcomes.comparator import Comparison, Outcome, automated_was_correct
from glassbox.outcomes.investigation import audit_provider_claims, corrected_records
from glassbox.policy.engine import Effect, RuleResult
from glassbox.trace.schema import DecisionTrace

OPTIMISTIC = {"monthly_income": max, "existing_emi": min, "property_value": max}
MISCALIBRATION_GAP = 0.05
MIN_SEGMENT_N = 25


def segment_key(trace: DecisionTrace) -> str:
    emp = next((rf.value for rf in trace.resolved_fields if rf.field == "employment_type"), "UNKNOWN")
    return f"{trace.product}/{emp}"


class Attributor:
    def __init__(self, engine: DecisionEngine):
        self.engine = engine

    def attribute(self, app: dict[str, Any], records: list[dict[str, Any]], trace: DecisionTrace,
                  outcome: Outcome, comparison: Comparison,
                  segment_stats: dict[str, dict[str, float]] | None = None) -> dict[str, Any] | None:
        if comparison.automated_correct is not False or outcome.bad_6m is None:
            return None
        bad = outcome.bad_6m
        eng = self.engine
        as_of = trace.decided_at
        ev = build_evidence(app, records, eng.registry, as_of)
        base = eng.evaluate(app, ev)
        base_risk = float(base.risk["risk"])
        employment = ev.value("employment_type")
        findings = outcome.findings or {}

        candidates: list[tuple[str, str, str, Callable[[], Evaluation]]] = []
        audit: list[dict[str, Any]] = []
        wrong_providers: list[str] = []
        fillable: list[tuple[str, str]] = []

        if findings:
            audit = audit_provider_claims(records, findings, employment)
            wrong_providers = sorted({a["provider"] for a in audit if not a["correct"]})
            for p in wrong_providers:
                fields = sorted({a["field"] for a in audit if a["provider"] == p and not a["correct"]})
                candidates.append(("SOURCE_ERROR", f"src:{p}", f"{p} misreported {', '.join(fields)}",
                                   lambda p=p: eng.evaluate(app, build_evidence(
                                       app, corrected_records(records, findings, providers={p}, as_of=as_of),
                                       eng.registry, as_of))))
            for m in trace.missing_information:
                if m.required_by == "REQ_FRESHNESS" or m.source in {s for s, _ in fillable}:
                    continue
                fillable.append((m.source, m.required_by))
                candidates.append(("MISSING_EVIDENCE", f"missing:{m.source}:{m.required_by}",
                                   f"{m.source} was not available at decision time",
                                   lambda s=m.source: eng.evaluate(app, build_evidence(
                                       app, corrected_records(records, findings, fill_sources={s}, as_of=as_of),
                                       eng.registry, as_of))))

        for c in trace.conflicts:
            if c.kind != "SOURCE_DISAGREEMENT" or c.field not in OPTIMISTIC:
                continue
            values = [float(cl.value) for cl in c.claims]
            rf = ev.resolved.get(c.field)
            alt = (rf.conservative_value if bad else OPTIMISTIC[c.field](values)) if rf else None
            if alt is not None and rf is not None and alt != rf.value:
                candidates.append(("CONFLICT_MISRESOLVED", f"conflict:{c.code}",
                                   f"{c.field} resolved to {rf.value:,.0f}; the other reading was {alt:,.0f}",
                                   lambda f=c.field, a=alt: eng.evaluate(app, ev, {f: a})))

        if not bad:  # declined a good borrower: was a rule or the threshold too strict?
            for p in base.policy:
                if p.result == RuleResult.FAIL and p.effect == Effect.REJECT:
                    candidates.append(("POLICY_TOO_STRICT", f"rule:{p.rule_id}", f"{p.rule_id}: {p.reason}",
                                       lambda r=p.rule_id: eng.evaluate(app, ev, waivers={r})))
            if base.policy_effect != Effect.REJECT:
                candidates.append(("THRESHOLD_GAP", "config:reject_min_risk",
                                   "decline threshold too strict for this profile",
                                   lambda: eng.with_config(reject_min_risk=eng.config["reject_min_risk"] * 1.4,
                                                           approve_max_risk=eng.config["approve_max_risk"] * 1.4)
                                   .evaluate(app, ev)))
        else:
            candidates.append(("THRESHOLD_GAP", "config:approve_max_risk", "approval threshold too permissive",
                               lambda: eng.with_config(approve_max_risk=eng.config["approve_max_risk"] * 0.7)
                               .evaluate(app, ev)))

        tried: list[dict[str, Any]] = []
        for cause, node, detail, fn in candidates:
            r = fn()
            tried.append({"cause": cause, "node": node, "detail": detail,
                          "counterfactual_verdict": r.automated_verdict.value,
                          "counterfactual_risk": round(float(r.risk["risk"]), 4),
                          "risk_delta": round(float(r.risk["risk"]) - base_risk, 4),
                          "flips": automated_was_correct(r.automated_verdict, bad)})

        flipping = [t for t in tried if t["flips"]]
        joint = None
        evidence_causes = [t for t in tried if t["cause"] in ("SOURCE_ERROR", "MISSING_EVIDENCE")]
        if not flipping and findings and evidence_causes:
            # no single fix suffices: try fixing all the evidence at once
            fixed = corrected_records(records, findings, providers=set(wrong_providers),
                                      fill_sources={s for s, _ in fillable}, as_of=as_of)
            r = eng.evaluate(app, build_evidence(app, fixed, eng.registry, as_of))
            joint = {"counterfactual_verdict": r.automated_verdict.value,
                     "counterfactual_risk": round(float(r.risk["risk"]), 4)}
            if automated_was_correct(r.automated_verdict, bad):
                flipping = evidence_causes

        if flipping:
            weights = [max(abs(t["risk_delta"]), 0.01) for t in flipping]
            total = sum(weights)
            blame = [{**t, "share": round(w / total, 4)} for t, w in zip(flipping, weights)]
        else:
            seg = segment_key(trace)
            stats = (segment_stats or {}).get(seg)
            miscal = bool(stats and stats.get("n", 0) >= MIN_SEGMENT_N and
                          stats["observed_bad_rate"] - stats["mean_predicted_risk"] > MISCALIBRATION_GAP)
            if bad and miscal:
                blame = [{"cause": "MODEL_MISCALIBRATION", "node": "model:risk", "share": 1.0,
                          "detail": f"segment {seg}: observed bad rate {stats['observed_bad_rate']:.1%} vs "
                                    f"predicted {stats['mean_predicted_risk']:.1%} (n={stats['n']:.0f})",
                          "counterfactual_verdict": None, "counterfactual_risk": None, "risk_delta": None,
                          "flips": None}]
            else:
                blame = [{"cause": "IRREDUCIBLE_RISK", "node": "model:risk", "share": 1.0,
                          "detail": ("evidence was accurate (or unverifiable) and the profile looked "
                                     f"{'safe' if bad else 'risky'}; no intervention changes the call"),
                          "counterfactual_verdict": None, "counterfactual_risk": None, "risk_delta": None,
                          "flips": None}]

        top = max(blame, key=lambda b: b["share"])
        return {
            "trace_id": trace.trace_id,
            "application_id": trace.application_id,
            "outcome_class": comparison.outcome_class.value,
            "automated_verdict": trace.decision.automated_verdict.value,
            "actual_bad": bad,
            "base_risk": round(base_risk, 4),
            "blame": blame,
            "interventions_tried": tried,
            "joint_evidence_fix": joint,
            "provider_audit": audit,
            "summary": f"{comparison.outcome_class.value}: primary cause {top['cause']} at {top['node']} "
                       f"({top['share']:.0%}) — {top['detail']}",
        }
