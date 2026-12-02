"""Deterministic policy gate.

Rules are data (``policy_pack.yaml``); checks are small named Python functions
(no ``eval``). Unlike LoanScope, where rules were pasted into an LLM prompt as
text, these rules *bind*: a failing REJECT rule makes approval impossible no
matter what the model or narrator says.

Each check sees the resolved evidence and also the *conservative* reading of
any conflicting evidence. A rule that passes on the resolved value but fails
on the conservative one is marked ``fragile`` and can trigger its
``fragile_effect`` (e.g. escalate instead of auto-approve).
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Callable

import yaml
from pydantic import BaseModel

from glassbox.evidence.facts import EvidenceBundle, ResolutionStatus
from glassbox.model.features import FEATURES

PACK_PATH = Path(__file__).with_name("policy_pack.yaml")


class RuleResult(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    NOT_EVALUABLE = "NOT_EVALUABLE"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    WAIVED = "WAIVED"


class Effect(str, Enum):
    REJECT = "REJECT"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    ESCALATE = "ESCALATE"
    CONDITION = "CONDITION"
    NONE = "NONE"

    @property
    def precedence(self) -> int:
        return {"REJECT": 4, "INSUFFICIENT_EVIDENCE": 3, "ESCALATE": 2, "CONDITION": 1, "NONE": 0}[self.value]


class PolicyEvaluation(BaseModel):
    rule_id: str
    category: str
    description: str
    result: RuleResult
    effect: Effect                  # what this evaluation does to the decision
    observed: Any = None
    threshold: Any = None
    fragile: bool = False           # passes only on the optimistic reading of the evidence
    conservative_observed: Any = None
    reason: str
    condition_text: str | None = None
    evidence_fields: list[str] = []


@dataclass
class PolicyContext:
    app: dict[str, Any]
    ev: EvidenceBundle
    features: dict[str, float]
    conservative_features: dict[str, float]


Check = Callable[[PolicyContext, dict[str, Any]], tuple]
CHECKS: dict[str, Check] = {}


def check(name: str):
    def deco(fn: Check) -> Check:
        CHECKS[name] = fn
        return fn
    return deco


def _nan(v: Any) -> bool:
    return v is None or (isinstance(v, float) and math.isnan(v))


def _hypothetical(ctx: PolicyContext, field: str) -> bool:
    """True when a what-if analysis has supplied this field (gap assumed closed)."""
    rf = ctx.ev.resolved.get(field)
    return rf is not None and rf.rationale.startswith("hypothetical")


# Each check returns (passed: bool | None, observed, threshold, reason, fields[, conservative_passed, cons_observed])
@check("age_at_maturity")
def _age(ctx: PolicyContext, p: dict) -> tuple:
    age = ctx.ev.value("age")
    if _nan(age):
        return None, None, None, "age not available", ["age"]
    at_maturity = age + ctx.app["tenure_months"] / 12
    ok = age >= p["min_age"] and at_maturity <= p["max_age_at_maturity"]
    return ok, round(at_maturity, 1), p["max_age_at_maturity"], f"age {age}, {at_maturity:.1f} at maturity", ["age"]


@check("min_bureau_score")
def _score(ctx: PolicyContext, p: dict) -> tuple:
    s = ctx.features["bureau_score"]
    if _nan(s):
        return None, None, p["min_score"], "no bureau file (thin-file / new to credit)", ["bureau_score"]
    return s >= p["min_score"], s, p["min_score"], f"bureau score {s:.0f} vs minimum {p['min_score']}", ["bureau_score"]


@check("max_dpd_events")
def _dpd(ctx: PolicyContext, p: dict) -> tuple:
    d = ctx.features["dpd_events_12m"]
    if _nan(d):
        return None, None, p["max_events"], "delinquency history unavailable", ["dpd_events_12m"]
    return d <= p["max_events"], d, p["max_events"], f"{d:.0f} delinquency events in 12 months", ["dpd_events_12m"]


@check("max_foir")
def _foir(ctx: PolicyContext, p: dict) -> tuple:
    cap = p["cap_home"] if ctx.app["product"] == "HOME" else p["cap_personal"]
    f, fc = ctx.features["foir"], ctx.conservative_features["foir"]
    if _nan(f):
        return None, None, cap, "income unknown, FOIR cannot be computed", ["monthly_income", "existing_emi"]
    return (f <= cap, round(f, 3), cap, f"FOIR {f:.0%} vs cap {cap:.0%}", ["monthly_income", "existing_emi"],
            (not _nan(fc)) and fc <= cap, None if _nan(fc) else round(fc, 3))


@check("max_ltv")
def _ltv(ctx: PolicyContext, p: dict) -> tuple:
    amount = ctx.app["requested_amount"]
    cap = next(c for limit, c in p["tiers"] if amount <= limit)
    ltv, ltvc = ctx.features["ltv"], ctx.conservative_features["ltv"]
    if _nan(ltv):
        return None, None, cap, "property value unknown", ["property_value"]
    return (ltv <= cap, round(ltv, 3), cap, f"LTV {ltv:.0%} vs tier cap {cap:.0%}", ["property_value"],
            (not _nan(ltvc)) and ltvc <= cap, None if _nan(ltvc) else round(ltvc, 3))


@check("kyc_verified")
def _kyc(ctx: PolicyContext, p: dict) -> tuple:
    v = ctx.ev.value("identity_verified")
    if v is None:
        return None, None, True, "KYC did not complete", ["identity_verified"]
    return bool(v), v, True, "identity verified" if v else "KYC provider could NOT verify identity", ["identity_verified"]


@check("income_independently_evidenced")
def _income_ev(ctx: PolicyContext, p: dict) -> tuple:
    independent = {f.provenance.source for f in ctx.ev.facts
                   if f.field == "monthly_income" and not f.provenance.self_declared}
    ok = bool(independent) or _hypothetical(ctx, "monthly_income")
    return ok, sorted(independent), ">=1 independent source", (
        f"income evidenced by {', '.join(sorted(independent))}" if ok else "income is only self-declared"), ["monthly_income"]


@check("valuation_present")
def _valuation(ctx: PolicyContext, p: dict) -> tuple:
    ok = any(f.provenance.source == "property_valuation" for f in ctx.ev.facts) or _hypothetical(ctx, "property_value")
    return ok, ok, True, "independent valuation on file" if ok else "no independent valuation", ["property_value"]


@check("no_unresolved_severe_conflict")
def _conflicts(ctx: PolicyContext, p: dict) -> tuple:
    severe = [c for c in ctx.ev.conflicts
              if c.severity.value in ("HIGH", "CRITICAL") and c.status == ResolutionStatus.UNRESOLVED]
    return (not severe, [c.code for c in severe], [], "no unresolved severe conflicts" if not severe
            else f"{len(severe)} unresolved severe conflict(s): {', '.join(c.code for c in severe)}",
            sorted({c.field for c in severe if c.field}))


@check("employment_confirmed")
def _employment(ctx: PolicyContext, p: dict) -> tuple:
    etype = ctx.ev.value("employment_type")
    if etype == "SELF_EMPLOYED":
        return "NA", None, None, "not applicable to self-employed", []
    v = ctx.ev.value("employment_confirmed")
    if v is None:
        return None, None, True, "employment verification did not respond", ["employment_confirmed"]
    return bool(v), v, True, "employment confirmed" if v else "employment NOT confirmed", ["employment_confirmed"]


@check("no_watchlisted_sole_source")
def _watchlist(ctx: PolicyContext, p: dict) -> tuple:
    """Turns learned source trust into a decision constraint (vendor watchlist)."""
    flagged = []
    for field in p["key_fields"]:
        rf = ctx.ev.resolved.get(field)
        if rf is None or rf.rationale.startswith("hypothetical"):
            continue
        support = [f for f in ctx.ev.facts if f.fact_id in rf.supporting_fact_ids and not f.provenance.self_declared]
        if support and all(f.source_reliability < p["min_trust"] for f in support):
            flagged.append(f"{field} via {', '.join(sorted({str(f.provenance.provider) for f in support}))}")
    return (not flagged, flagged, p["min_trust"],
            "no key fact rests solely on a watchlisted provider" if not flagged
            else "rests solely on watchlisted provider(s): " + "; ".join(flagged),
            [f.split(" via ")[0] for f in flagged])


@check("amount_below")
def _amount(ctx: PolicyContext, p: dict) -> tuple:
    a = ctx.app["requested_amount"]
    return a <= p["max_auto_amount"], a, p["max_auto_amount"], f"requested ₹{a:,.0f}", []


@check("no_protected_features")
def _protected(ctx: PolicyContext, p: dict) -> tuple:
    used = sorted(set(p["protected"]) & set(FEATURES))
    return not used, used, [], "model uses no protected attributes" if not used else f"model uses {used}", []


class PolicyEngine:
    def __init__(self, pack: dict[str, Any] | None = None):
        if pack is None:
            pack = yaml.safe_load(PACK_PATH.read_text())
        self.pack = pack
        self.rules: list[dict[str, Any]] = pack["rules"]
        raw = yaml.safe_dump(pack, sort_keys=True).encode()
        self.version = f"policy-{pack['version']}-{hashlib.sha256(raw).hexdigest()[:8]}"
        unknown = [r["check"] for r in self.rules if r["check"] not in CHECKS]
        if unknown:
            raise ValueError(f"policy pack references unknown checks: {unknown}")

    def evaluate(self, ctx: PolicyContext, waivers: set[str] | None = None) -> list[PolicyEvaluation]:
        waivers = waivers or set()
        out: list[PolicyEvaluation] = []
        for rule in self.rules:
            base = dict(rule_id=rule["id"], category=rule["category"], description=rule["description"])
            if "applies_to" in rule and ctx.app["product"] not in rule["applies_to"]:
                out.append(PolicyEvaluation(**base, result=RuleResult.NOT_APPLICABLE, effect=Effect.NONE,
                                            reason=f"not applicable to {ctx.app['product']} loans"))
                continue
            res = CHECKS[rule["check"]](ctx, rule.get("params", {}))
            passed, observed, threshold, reason, fields = res[:5]
            cons_pass, cons_obs = (res[5], res[6]) if len(res) > 5 else (passed, observed)
            ev = dict(**base, observed=observed, threshold=threshold, reason=reason, evidence_fields=fields,
                      conservative_observed=cons_obs if len(res) > 5 else None)
            if passed == "NA":
                out.append(PolicyEvaluation(**ev, result=RuleResult.NOT_APPLICABLE, effect=Effect.NONE))
            elif rule["id"] in waivers:
                out.append(PolicyEvaluation(**ev, result=RuleResult.WAIVED, effect=Effect.NONE))
            elif passed is None:
                effect = Effect(rule["on_missing"])
                out.append(PolicyEvaluation(**ev, result=RuleResult.NOT_EVALUABLE, effect=effect,
                                            condition_text=rule.get("condition_text") if effect == Effect.CONDITION else None))
            elif not passed:
                effect = Effect(rule["effect_on_fail"])
                out.append(PolicyEvaluation(**ev, result=RuleResult.FAIL, effect=effect,
                                            condition_text=rule.get("condition_text") if effect == Effect.CONDITION else None))
            elif cons_pass is False and "fragile_effect" in rule:
                effect = Effect(rule["fragile_effect"])
                out.append(PolicyEvaluation(**{**ev, "reason": reason + " — but fails on the conservative reading "
                                               f"of conflicting evidence ({cons_obs})"},
                                            result=RuleResult.PASS, effect=effect, fragile=True,
                                            condition_text=rule.get("condition_text") if effect == Effect.CONDITION else None))
            else:
                out.append(PolicyEvaluation(**ev, result=RuleResult.PASS, effect=Effect.NONE))
        return out


def strongest_effect(evals: list[PolicyEvaluation]) -> Effect:
    return max((e.effect for e in evals), key=lambda e: e.precedence, default=Effect.NONE)
