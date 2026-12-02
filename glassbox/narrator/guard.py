"""Grounding guard: a narrative may only state what the DecisionTrace says.

Checks, in order:
1. the final verdict code appears verbatim, and no *other* verdict code is
   mentioned (except the engine's automated verdict, which may be quoted);
2. every number in the text matches a number in the trace (or a derived form:
   probability as %, rupee amount in lakh), within the rounding the text used;
3. every policy-rule id and data-provider name mentioned exists in the trace;
4. no promises the system cannot make ("guaranteed", "risk-free", ...).

Anything that fails is reported; the caller falls back to the template.
"""

from __future__ import annotations

import bisect
import json
import re
from dataclasses import dataclass, field
from typing import Any

from glassbox.trace.schema import DecisionTrace, Verdict

# a number is a standalone token: not glued to letters/digits/ids on either side (e.g. "n625", "U014", "f7")
NUM_RE = re.compile(r"(?<![A-Za-z0-9_.\-])(\d{1,3}(?:,\d{2,3})+|\d+)(\.\d+)?(?![A-Za-z0-9_])")
RULE_RE = re.compile(r"\bP\d{3}(?:_[A-Z_]+)?\b")
BANNED = ("guarantee", "risk-free", "risk free", "certain to repay", "will definitely", "100% safe", "cannot default")
DEFINITIONAL = {60.0, 6.0}            # "60+ days past due within 6 months" — the target definition


@dataclass
class GroundingReport:
    grounded: bool
    issues: list[str] = field(default_factory=list)
    numbers_checked: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {"grounded": self.grounded, "issues": self.issues, "numbers_checked": self.numbers_checked}


def _trace_text(trace: DecisionTrace) -> str:
    d = trace.model_dump(mode="json", exclude={"evidence_graph"})
    return json.dumps(d, ensure_ascii=False)


def allowed_numbers(trace: DecisionTrace) -> list[float]:
    raw = _trace_text(trace)
    vals: set[float] = set(DEFINITIONAL)
    for m in re.finditer(r"-?\d+(?:\.\d+)?(?:[eE]-?\d+)?", raw):
        try:
            v = abs(float(m.group(0)))
        except ValueError:
            continue
        vals.add(v)
        if v <= 1.0:
            vals.add(v * 100)              # probability / share shown as a percentage
        if v >= 1e4:
            vals.add(v / 1e5)              # rupees in lakh
            vals.add(v / 1e7)              # rupees in crore
    return sorted(vals)


def _tolerance(token: str, decimals: str | None) -> float:
    places = len(decimals) - 1 if decimals else 0
    return 0.5 * 10 ** (-places) + 1e-9


def _matches(x: float, tol: float, allowed: list[float]) -> bool:
    i = bisect.bisect_left(allowed, x - tol)
    return i < len(allowed) and allowed[i] <= x + tol


def check(text: str, trace: DecisionTrace) -> GroundingReport:
    issues: list[str] = []
    verdict = trace.decision.verdict.value
    if verdict not in text:
        issues.append(f"final verdict {verdict} is not stated")
    trace_raw = _trace_text(trace)
    # verdicts the record itself discusses (automated call, value-of-information flip ranges) may be quoted
    quotable = {verdict, trace.decision.automated_verdict.value}
    quotable |= {v.value for v in Verdict
                 if any(v.value in (m.flip_detail or "") for m in trace.missing_information)}
    for v in Verdict:
        if v.value not in quotable and re.search(rf"\b{v.value}\b", text):
            issues.append(f"mentions verdict {v.value}, which is not this decision")

    allowed = allowed_numbers(trace)
    n = 0
    for m in NUM_RE.finditer(text):
        whole, dec = m.group(1), m.group(2)
        x = float(whole.replace(",", "") + (dec or ""))
        n += 1
        if not _matches(x, _tolerance(whole, dec), allowed):
            issues.append(f"number {m.group(0)} does not appear in the decision record")

    rule_ids = {p.rule_id for p in trace.policy_evaluations}
    for rid in set(RULE_RE.findall(text)):
        if not any(r == rid or r.startswith(rid + "_") for r in rule_ids):
            issues.append(f"policy rule {rid} was not evaluated for this decision")
    from glassbox.evidence.registry import SourceTrustRegistry
    for provider in SourceTrustRegistry().beliefs:
        if provider in text and provider not in trace_raw:
            issues.append(f"provider {provider} is not part of this decision's evidence")

    low = text.lower()
    for phrase in BANNED:
        if phrase in low:
            issues.append(f"makes an unsupported promise ('{phrase}')")
    return GroundingReport(grounded=not issues, issues=issues, numbers_checked=n)
