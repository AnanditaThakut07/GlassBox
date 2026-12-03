"""The GlassBox decision engine.

``decide()`` runs the full pipeline for one application and returns a
:class:`DecisionTrace`:

1. ingest provider records into provenance-tracked facts
2. resolve conflicting claims, detect invariant breaks
3. detect missing / stale evidence
4. score risk with uncertainty (ensemble, conformal, novelty)
5. explain the score and push weights back onto facts
6. evaluate the binding policy pack (also on the conservative reading)
7. synthesize a verdict and a decision confidence
8. value of information: would closing a gap / flipping a conflict change it?

The core (:meth:`DecisionEngine.evaluate`) is a pure function of
(application, evidence, overrides), so the same code is reused for what-if
analysis and for counterfactual error attribution after outcomes arrive.
"""

from __future__ import annotations

import copy
import hashlib
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Protocol

import yaml

from glassbox.decision.overrides import FIELD_SOURCES, with_overrides
from glassbox.evidence.builder import build_evidence
from glassbox.evidence.facts import EvidenceBundle, ResolutionStatus
from glassbox.evidence.registry import SourceTrustRegistry
from glassbox.model.explain import attribute_to_evidence
from glassbox.model.features import build_features
from glassbox.model.risk import RiskModel
from glassbox.policy.engine import (Effect, PolicyContext, PolicyEngine, PolicyEvaluation, RuleResult,
                                    strongest_effect)
from glassbox.trace.schema import (DecisionBlock, DecisionTrace, EvidenceItem, ReasoningStep, Uncertainty,
                                   Verdict, Versions)
from glassbox.world.generator import emi

ENGINE_VERSION = "glassbox-engine/0.5"
CONFIG_PATH = Path(__file__).with_name("decision_config.yaml")

# Plausible extremes for value-of-information analysis, per missing SOURCE: a missing
# source hides every field it would have supplied, so all of them vary together.
VOI_SCENARIOS: dict[str, Any] = {
    "credit_bureau": lambda ev: [{"bureau_score": 610, "dpd_events_12m": 2, "enquiries_6m": 5},
                                 {"bureau_score": 790, "dpd_events_12m": 0, "enquiries_6m": 0}],
    "bank_statement": lambda ev: [{"monthly_income": _income_range(ev)[0], "bounce_count_6m": 4},
                                  {"monthly_income": _income_range(ev)[1], "bounce_count_6m": 0}],
    "income_proof": lambda ev: [{"monthly_income": v} for v in _income_range(ev)],
    "employer_verification": lambda ev: [{"employment_confirmed": False}, {"employment_confirmed": True}],
    "kyc": lambda ev: [{"identity_verified": False}, {"identity_verified": True}],
    "property_valuation": lambda ev: [{"property_value": v} for v in _property_range(ev)],
}


def inputs_digest(app: dict[str, Any], records: list[dict[str, Any]]) -> str:
    """Canonical digest of everything the decision was made from (application + every provider record)."""
    import json
    raw = json.dumps({"app": app, "records": records}, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def _income_range(ev: EvidenceBundle) -> list[float]:
    vals = [float(f.value) for f in ev.facts if f.field == "monthly_income"]
    hi = max(vals) if vals else 50000.0
    return [round(hi * 0.6, -2), hi]


def _property_range(ev: EvidenceBundle) -> list[float]:
    vals = [float(f.value) for f in ev.facts if f.field == "property_value"]
    hi = max(vals) if vals else 0.0
    return [round(hi * 0.8, -3), hi] if hi else []


class ConfidenceModel(Protocol):
    version: str

    def predict(self, meta: dict[str, float]) -> tuple[float, dict[str, Any]]: ...


class RiskOverlay(Protocol):
    version: str

    def adjust(self, segment: str, risk: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]: ...


@dataclass
class Evaluation:
    """Everything the engine concluded for one (application, evidence, overrides)."""

    features: dict[str, float]
    conservative_features: dict[str, float]
    risk: dict[str, Any]
    policy: list[PolicyEvaluation]
    policy_effect: Effect
    automated_verdict: Verdict
    verdict: Verdict
    p_outcome_aligned: float
    penalties: dict[str, float]
    structural_confidence: float
    confidence: float
    confidence_source: str
    learned_adjustment: Optional[dict[str, Any]]
    rationale: list[str]
    conditions: list[str]
    counter_offer_amount: Optional[float] = None
    escalation_reason: Optional[str] = None
    meta: dict[str, float] = field(default_factory=dict)


def load_decision_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    return yaml.safe_load(path.read_text())


class DecisionEngine:
    def with_config(self, **changes: Any) -> "DecisionEngine":
        """A copy of this engine with some decision thresholds changed (for what-if analysis)."""
        clone = copy.copy(self)
        clone.config = {**self.config, **changes}
        return clone

    def __init__(self, model: RiskModel, registry: SourceTrustRegistry | None = None,
                 policy: PolicyEngine | None = None, config: dict[str, Any] | None = None,
                 confidence_model: ConfidenceModel | None = None, risk_overlay: RiskOverlay | None = None):
        self.model = model
        self.registry = registry or SourceTrustRegistry()
        self.policy = policy or PolicyEngine()
        self.config = config or load_decision_config()
        self.confidence_model = confidence_model
        self.risk_overlay = risk_overlay
        raw = yaml.safe_dump(self.config, sort_keys=True).encode()
        self.config_version = f"decision-{self.config['version']}-{hashlib.sha256(raw).hexdigest()[:8]}"

    # ------------------------------------------------------------------ core
    def evaluate(self, app: dict[str, Any], ev: EvidenceBundle, overrides: dict[str, Any] | None = None,
                 allow_counter_offer: bool = True, waivers: set[str] | None = None) -> Evaluation:
        cfg = self.config
        if overrides:
            ev = with_overrides(ev, overrides)
        cons = {f: rf.conservative_value for f, rf in ev.resolved.items() if rf.conservative_value is not None}
        x = build_features(app, ev)
        xc = build_features(app, ev, cons)
        risk = self.model.predict_one(x)
        overlay_info = None
        if self.risk_overlay is not None:
            risk, overlay_info = self.risk_overlay.adjust(f"{app['product']}/{ev.value('employment_type')}", risk)
        policy = self.policy.evaluate(PolicyContext(app, ev, x, xc), waivers)
        effect = strongest_effect(policy)
        failing = [p for p in policy if p.effect != Effect.NONE]
        rationale: list[str] = []
        conditions = [p.condition_text for p in policy if p.effect == Effect.CONDITION and p.condition_text]
        counter: Optional[float] = None
        r = float(risk["risk"])
        p_aligned = 1 - r

        # 1) what the engine would do on its own (no human in the loop)
        if effect == Effect.REJECT:
            automated = Verdict.REJECT
            p_aligned = r
            rationale.append("policy: " + "; ".join(p.reason for p in failing if p.effect == Effect.REJECT))
        elif r >= cfg["reject_min_risk"]:
            automated = Verdict.REJECT
            p_aligned = r
            rationale.append(f"risk {r:.1%} is above the decline threshold {cfg['reject_min_risk']:.0%}")
        elif r <= cfg["approve_max_risk"]:
            automated = Verdict.CONDITIONAL_APPROVE if conditions else Verdict.APPROVE
            rationale.append(f"risk {r:.1%} is within appetite (≤ {cfg['approve_max_risk']:.0%})")
        else:
            automated = Verdict.REJECT
            p_aligned = r
            rationale.append(f"risk {r:.1%} is in the grey zone "
                             f"({cfg['approve_max_risk']:.0%}–{cfg['reject_min_risk']:.0%})")
            if allow_counter_offer:
                for frac in cfg["counter_offer_fractions"]:
                    amt = round(app["requested_amount"] * frac, -3)
                    app2 = {**app, "requested_amount": amt,
                            "new_emi": round(emi(amt, app["interest_rate"], app["tenure_months"]), 0)}
                    sub = self.evaluate(app2, ev, None, allow_counter_offer=False, waivers=waivers)
                    if sub.automated_verdict.extends_credit and sub.policy_effect.precedence < Effect.ESCALATE.precedence:
                        automated, counter = Verdict.CONDITIONAL_APPROVE, amt
                        p_aligned = 1 - float(sub.risk["risk"])
                        conditions.append(f"Counter-offer: sanction ₹{amt:,.0f} ({frac:.0%} of request) — "
                                          f"risk falls to {sub.risk['risk']:.1%}")
                        break

        # 2) evidence-quality penalties -> structural confidence
        penalties = self._penalties(ev, risk, policy)
        structural = p_aligned
        for v in penalties.values():
            structural *= v
        structural = round(max(0.01, min(0.99, structural)), 4)

        meta = self.meta_features(app, ev, x, risk, policy, automated, p_aligned, structural)
        confidence, source, learned = structural, "structural-v1", None
        if self.confidence_model is not None:
            confidence, learned = self.confidence_model.predict(meta)
            confidence = round(float(confidence), 4)
            source = self.confidence_model.version
        if overlay_info:
            learned = {**(learned or {}), "risk_overlay": overlay_info}

        # 3) final verdict with escalation / evidence gates
        verdict, reason = automated, None
        if effect == Effect.REJECT:
            pass  # policy declines are binding, never escalated for low confidence
        elif effect == Effect.INSUFFICIENT_EVIDENCE:
            verdict = Verdict.INSUFFICIENT_EVIDENCE
            reason = "; ".join(p.reason for p in failing if p.effect == Effect.INSUFFICIENT_EVIDENCE)
            rationale.append("cannot decide yet: " + reason)
        elif effect == Effect.ESCALATE:
            verdict = Verdict.ESCALATE_TO_HUMAN
            reason = "; ".join(p.reason for p in failing if p.effect == Effect.ESCALATE)
            rationale.append("policy requires human review: " + reason)
        elif counter is None and automated == Verdict.REJECT and r < cfg["reject_min_risk"]:
            verdict = Verdict.ESCALATE_TO_HUMAN
            reason = "grey-zone risk and no counter-offer brings it within appetite"
        # The confidence floor gates automation of credit-extending decisions (where a wrong call
        # costs money). Declines keep their honest P(outcome aligned) for auditing and learning.
        block = (learned or {}).get("automation_block")
        if verdict == automated and automated.extends_credit and (confidence < cfg["min_auto_confidence"] or block):
            verdict = Verdict.ESCALATE_TO_HUMAN
            reason = (f"decision confidence {confidence:.0%} is below the automation floor "
                      f"{cfg['min_auto_confidence']:.0%}" if confidence < cfg["min_auto_confidence"]
                      else f"confidence {confidence:.0%} clears the floor, but {block}")
            rationale.append(reason)

        return Evaluation(x, xc, risk, policy, effect, automated, verdict, round(p_aligned, 4), penalties,
                          structural, confidence, source, learned, rationale, conditions, counter, reason, meta)

    def _penalties(self, ev: EvidenceBundle, risk: dict, policy: list[PolicyEvaluation]) -> dict[str, float]:
        P = self.config["penalties"]
        out: dict[str, float] = {}
        for c in ev.conflicts:
            severe = c.severity.value in ("HIGH", "CRITICAL")
            if c.status == ResolutionStatus.UNRESOLVED:
                k, v = (f"conflict:{c.code}", P["unresolved_severe_conflict"] if severe else P["unresolved_conflict"])
            else:
                k, v = f"conflict:{c.code}", P["resolved_conflict"]
            out[k] = v
        for m in ev.missing:
            if m.required_by == "REQ_FRESHNESS":
                out[f"stale:{m.source}"] = P["stale_evidence"]
            elif m.severity.value in ("HIGH", "CRITICAL"):
                out[f"missing:{m.source}"] = P["missing_high"]
            else:
                out[f"missing:{m.source}"] = P["missing_medium"]
        if any(p.fragile for p in policy):
            out["fragile_policy_pass"] = P["fragile_policy_pass"]
        if risk["conformal_set"] == "AMBIGUOUS":
            out["conformal_ambiguous"] = P["conformal_ambiguous"]
        if risk["novelty_percentile"] > 0.95:
            out["novel_applicant"] = P["novelty_above_p95"]
        std_mult = 1 - P["ensemble_std_scale"] * float(risk["ensemble_std"])
        if std_mult < 0.999:
            out["model_disagreement"] = round(max(0.5, std_mult), 4)
        return out

    def meta_features(self, app, ev, x, risk, policy, automated, p_aligned, structural) -> dict[str, float]:
        """Inputs for the learned confidence model (one row per decision)."""
        sev = lambda c: c.severity.value in ("HIGH", "CRITICAL")
        trusts = [f.effective_reliability for f in ev.facts if not f.provenance.self_declared]
        r = float(risk["risk"])
        return {
            "p_outcome_aligned": p_aligned,
            "structural_confidence": structural,
            "risk": r,
            "distance_to_approve_threshold": r - self.config["approve_max_risk"],
            "ensemble_std": float(risk["ensemble_std"]),
            "risk_band_width": float(risk["risk_high"] - risk["risk_low"]),
            "conformal_ambiguous": 1.0 if risk["conformal_set"] == "AMBIGUOUS" else 0.0,
            "novelty_percentile": float(risk["novelty_percentile"]),
            "n_conflicts": float(len(ev.conflicts)),
            "n_unresolved_severe": float(sum(1 for c in ev.conflicts if sev(c) and c.status == ResolutionStatus.UNRESOLVED)),
            "n_missing": float(len(ev.missing)),
            "n_missing_high": float(sum(1 for m in ev.missing if m.severity.value in ("HIGH", "CRITICAL"))),
            "min_source_trust": min(trusts) if trusts else 0.5,
            "mean_source_trust": sum(trusts) / len(trusts) if trusts else 0.5,
            "income_belief": float(ev.resolved["monthly_income"].belief_confidence) if "monthly_income" in ev.resolved else 0.0,
            "fragile_pass": 1.0 if any(p.fragile for p in policy) else 0.0,
            "extends_credit": 1.0 if automated.extends_credit else 0.0,
            "is_home_loan": 1.0 if app["product"] == "HOME" else 0.0,
            "employment_gig": float(x["employment_gig"]),
            "employment_self": 1.0 if (x["employment_salaried"] == 0 and x["employment_gig"] == 0) else 0.0,
            "foir": 0.0 if math.isnan(x["foir"]) else float(x["foir"]),
        }

    # --------------------------------------------------------------- decide
    def decide(self, app: dict[str, Any], records: list[dict[str, Any]], as_of: str | None = None) -> DecisionTrace:
        ev = build_evidence(app, records, self.registry, as_of)
        res = self.evaluate(app, ev)

        # 8) value of information: would closing a gap, or reading a conflict the other way, change the call?
        flips: list[str] = []
        voi_blocks: list[str] = []      # gaps that could turn this call into its opposite
        for m in ev.missing:
            if m.source in VOI_SCENARIOS and m.required_by != "REQ_FRESHNESS":
                scenarios = VOI_SCENARIOS[m.source](ev)
                if not scenarios:
                    continue
                evals = [self.evaluate(app, ev, s) for s in scenarios]
                outs = {e.verdict for e in evals}
                risks = [float(e.risk["risk"]) for e in evals]
                m.could_flip_decision = len(outs) > 1
                m.flip_detail = ((f"verdict ranges over {sorted(v.value for v in outs)} across plausible values"
                                  if len(outs) > 1 else f"verdict stays {next(iter(outs)).value} across plausible values")
                                 + f"; risk {min(risks):.1%}–{max(risks):.1%}")
                if m.could_flip_decision:
                    flips.append(m.missing_id)
                    # hold only for a true reversal; a gap that could merely route the file to a human is not one
                    if res.verdict.extends_credit and Verdict.REJECT in outs:
                        voi_blocks.append(f"missing {m.source} could turn this approval into a decline")
                    elif (res.verdict == Verdict.REJECT and res.policy_effect != Effect.REJECT
                          and any(v.extends_credit for v in outs)):
                        voi_blocks.append(f"missing {m.source} could turn this decline into an approval")
        # decision-critical conflicts: resolve the other (conservative) way
        critical: list[str] = []
        for c in ev.conflicts:
            if c.kind == "SOURCE_DISAGREEMENT" and c.field in ev.resolved:
                rf = ev.resolved[c.field]
                if rf.conservative_value is not None and rf.conservative_value != rf.value:
                    alt = self.evaluate(app, ev, {c.field: rf.conservative_value})
                    c.decision_critical = alt.verdict != res.verdict
                    if c.decision_critical and res.verdict.extends_credit and not alt.verdict.extends_credit:
                        critical.append(c.code)

        # 9) self-audit gate: the engine may not finalise a call its own audit says could be the opposite
        gate = None
        if voi_blocks and (res.verdict.extends_credit or res.verdict == Verdict.REJECT):
            res.verdict = Verdict.INSUFFICIENT_EVIDENCE
            res.escalation_reason = "self-audit: " + "; ".join(voi_blocks)
            res.rationale.append(res.escalation_reason)
            gate = res.escalation_reason
        elif critical and res.verdict.extends_credit:
            res.verdict = Verdict.ESCALATE_TO_HUMAN
            res.escalation_reason = "self-audit: decision-critical conflict " + ", ".join(critical) + \
                                    " (the risk-averse reading would not extend credit)"
            res.rationale.append(res.escalation_reason)
            gate = res.escalation_reason

        contribs = self.model.explain(res.features)
        fact_weights = {w["fact_id"]: w for w in attribute_to_evidence(contribs, ev)}
        trace = self._build_trace(app, ev, res, contribs, fact_weights, flips, inputs_digest(app, records), gate)
        from glassbox.graph.builder import build_graph, digest  # local import: graph depends on trace schema
        trace.evidence_graph = digest(build_graph(trace))
        return trace

    def _build_trace(self, app, ev: EvidenceBundle, res: Evaluation, contribs, fact_weights, flips,
                     inputs: str = "", gate: str | None = None) -> DecisionTrace:
        supporting = {fid for rf in ev.resolved.values() for fid in rf.supporting_fact_ids}
        rejected = {fid for rf in ev.resolved.values() for fid in rf.rejected_fact_ids}
        evidence = []
        for f in ev.facts:
            w = fact_weights.get(f.fact_id, {})
            evidence.append(EvidenceItem(
                fact_id=f.fact_id, field=f.field, value=f.value, source=f.provenance.source,
                provider=f.provenance.provider, record_id=f.provenance.record_id,
                observed_at=f.provenance.observed_at, freshness_days=f.provenance.freshness_days,
                is_stale=f.provenance.is_stale, self_declared=f.provenance.self_declared,
                source_reliability=f.source_reliability, effective_reliability=f.effective_reliability,
                resolution_role="SUPPORTING" if f.fact_id in supporting else
                ("REJECTED" if f.fact_id in rejected else "CONTEXT"),
                model_weight=w.get("weight", 0.0), via_features=w.get("via_features", [])))
        evidence.sort(key=lambda e: abs(e.model_weight), reverse=True)

        r = res.risk
        top = [c for c in contribs if abs(c["contribution"]) > 0][:3]
        n_recv = len({f.provenance.record_id for f in ev.facts})
        policy_fail = [p.rule_id for p in res.policy if p.effect != Effect.NONE]
        steps = [
            ReasoningStep(step=1, name="INGEST", summary=f"{n_recv} provider records received; unavailable: "
                          f"{', '.join(ev.unavailable_sources) or 'none'}",
                          inputs=sorted({f.provenance.record_id for f in ev.facts})),
            ReasoningStep(step=2, name="RESOLVE", summary=f"{len(ev.resolved)} fields resolved; "
                          f"{len(ev.conflicts)} conflict(s) detected",
                          inputs=[c.conflict_id for c in ev.conflicts],
                          outputs={k: rf.value for k, rf in ev.resolved.items()
                                   if k in ("monthly_income", "existing_emi", "property_value", "bureau_score")}),
            ReasoningStep(step=3, name="DETECT_GAPS", summary=f"{len(ev.missing)} missing/stale item(s)",
                          inputs=[m.missing_id for m in ev.missing]),
            ReasoningStep(step=4, name="SCORE", summary=f"P(60+ DPD in 6m) = {r['risk']:.1%} "
                          f"[{r['risk_low']:.1%} – {r['risk_high']:.1%}], conformal set {r['conformal_set']}",
                          outputs={k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()}),
            ReasoningStep(step=5, name="EXPLAIN", summary="top drivers: " + ", ".join(
                f"{c['feature']} ({c['contribution']:+.2f})" for c in top),
                          inputs=[e.fact_id for e in evidence[:5]]),
            ReasoningStep(step=6, name="POLICY", summary=f"{sum(p.result == RuleResult.PASS for p in res.policy)} pass, "
                          f"{sum(p.result == RuleResult.FAIL for p in res.policy)} fail, "
                          f"{sum(p.result == RuleResult.NOT_EVALUABLE for p in res.policy)} not evaluable; "
                          f"binding effect {res.policy_effect.value}", inputs=policy_fail),
            ReasoningStep(step=7, name="SYNTHESIZE", summary=f"{res.verdict.value} (automated: "
                          f"{res.automated_verdict.value}) with confidence {res.confidence:.0%}",
                          outputs={"penalties": res.penalties, "confidence_source": res.confidence_source}),
            ReasoningStep(step=8, name="VALUE_OF_INFORMATION",
                          summary=f"{len(flips)} missing item(s) could change the verdict; "
                                  f"{sum(1 for c in ev.conflicts if c.decision_critical)} decision-critical conflict(s)",
                          inputs=flips + [c.conflict_id for c in ev.conflicts if c.decision_critical]),
            ReasoningStep(step=9, name="SELF_AUDIT_GATE",
                          summary=gate or (
                              f"no override needed: the call is already with a human or awaiting documents, and "
                              f"{len(flips)} gap(s) / {sum(1 for c in ev.conflicts if c.decision_critical)} conflict(s) "
                              f"could change it" if (flips or any(c.decision_critical for c in ev.conflicts))
                              and not res.verdict.extends_credit
                              else "passed: no gap or conflict could turn this call into its opposite"),
                          outputs={"verdict": res.verdict.value, "overridden": gate is not None}),
        ]

        actions = [m.request_action for m in ev.missing if m.could_flip_decision or
                   res.verdict == Verdict.INSUFFICIENT_EVIDENCE]
        actions += [f"Resolve {c.code} ({c.field})" for c in ev.conflicts if c.decision_critical]
        decision = DecisionBlock(
            verdict=res.verdict, automated_verdict=res.automated_verdict,
            decision_confidence=res.confidence, confidence_source=res.confidence_source,
            rationale=res.rationale, conditions=res.conditions, counter_offer_amount=res.counter_offer_amount,
            escalation_reason=res.escalation_reason, required_actions=list(dict.fromkeys(actions)))
        model_version = self.model.version + (f"+{self.risk_overlay.version}" if self.risk_overlay else "")
        versions = Versions(engine=ENGINE_VERSION, model=model_version, policy=self.policy.version,
                            decision_config=self.config_version, source_trust=self.registry.version(),
                            confidence_model=res.confidence_source)
        tid = hashlib.sha256(f"{app['application_id']}|{ev.as_of}|{versions.model_dump_json()}|{inputs}".encode()).hexdigest()[:10]
        return DecisionTrace(
            trace_id=f"DT-{app['application_id']}-{tid}", application_id=app["application_id"],
            decided_at=ev.as_of, product=app["product"], requested_amount=app["requested_amount"],
            versions=versions, evidence_used=evidence, resolved_fields=list(ev.resolved.values()),
            reasoning_path=steps,
            uncertainty=Uncertainty(risk=round(float(r["risk"]), 4), risk_low=round(float(r["risk_low"]), 4),
                                    risk_high=round(float(r["risk_high"]), 4),
                                    ensemble_std=round(float(r["ensemble_std"]), 4),
                                    conformal_set=r["conformal_set"],
                                    novelty_percentile=round(float(r["novelty_percentile"]), 4),
                                    structural_confidence=res.structural_confidence, penalties=res.penalties,
                                    learned_adjustment=res.learned_adjustment,
                                    confidence_inputs={k: round(float(v), 5) for k, v in res.meta.items()}),
            conflicts=ev.conflicts, missing_information=ev.missing, policy_evaluations=res.policy,
            decision=decision, model_explanation=contribs, inputs_digest=inputs)
