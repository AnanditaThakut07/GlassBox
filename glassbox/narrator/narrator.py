"""Plain-English explanation of a decision, grounded in its DecisionTrace.

The deterministic template is always produced and is grounded by construction.
Optionally (``GLASSBOX_LLM=1`` and the ``anthropic`` package installed), Claude
rewrites it for a loan officer; that rewrite is shown **only if** it passes the
grounding guard — otherwise the template is returned with the guard's reasons.
The LLM never decides anything: it only rephrases facts the engine produced.
"""

from __future__ import annotations

import os
from typing import Any

from glassbox.narrator.guard import check
from glassbox.trace.schema import DecisionTrace, Verdict

LLM_MODEL = os.environ.get("GLASSBOX_LLM_MODEL", "claude-opus-5-5")

VERDICT_TEXT = {
    Verdict.APPROVE: "approve the loan as requested",
    Verdict.CONDITIONAL_APPROVE: "approve, subject to the conditions below",
    Verdict.REJECT: "decline the application",
    Verdict.ESCALATE_TO_HUMAN: "refer the file to a human underwriter",
    Verdict.INSUFFICIENT_EVIDENCE: "hold the file until missing evidence is supplied",
}

FEATURE_TEXT = {
    "foir": "share of income already going to EMIs (FOIR)",
    "bureau_score": "credit bureau score",
    "dpd_events_12m": "late payments in the last 12 months",
    "bounce_count_6m": "bounced debits in the last 6 months",
    "ltv": "loan-to-value",
    "interest_rate": "interest rate",
}


def _pct(x: float, places: int = 1) -> str:
    return f"{x * 100:.{places}f}%"


def template_narrative(trace: DecisionTrace) -> str:
    d, u = trace.decision, trace.uncertainty
    lines = [f"Decision: {d.verdict.value} — {VERDICT_TEXT[d.verdict]}."]
    if d.verdict != d.automated_verdict:
        lines.append(f"On its own the engine would have returned {d.automated_verdict.value}; "
                     f"it handed the call over because {d.escalation_reason or 'its checks required it'}.")
    lines.append("")
    lines.append("Why:")
    lines += [f"- {r}" for r in d.rationale]

    lines.append("")
    lines.append(f"Risk: estimated chance of going 60+ days past due within 6 months is {_pct(u.risk)} "
                 f"(plausible range {_pct(u.risk_low)} to {_pct(u.risk_high)}).")
    lines.append(f"Confidence that this decision is right: {_pct(d.decision_confidence, 0)} "
                 f"(source: {d.confidence_source}).")
    if u.penalties:
        hits = ", ".join(k.replace("_", " ") for k in u.penalties)
        lines.append(f"Confidence was reduced for: {hits}.")

    drivers = sorted(trace.model_explanation, key=lambda c: -abs(c.get("contribution", 0)))[:3]
    if drivers:
        lines.append("")
        lines.append("Biggest drivers of the risk estimate:")
        for c in drivers:
            name = FEATURE_TEXT.get(c["feature"], c["feature"].replace("_", " "))
            way = "lowers" if c["contribution"] < 0 else "raises"
            val = c.get("value")
            shown = f" = {val:g}" if isinstance(val, (int, float)) else ""
            lines.append(f"- {name}{shown} {way} risk")

    if trace.conflicts:
        lines.append("")
        lines.append("Conflicting evidence:")
        for c in trace.conflicts[:4]:
            claims = "; ".join(f"{cl.provider or 'applicant'} says {cl.value}" for cl in c.claims)
            crit = " This conflict could change the decision." if c.decision_critical else ""
            lines.append(f"- {c.field or c.code}: {claims}. {c.rationale}.{crit}")

    if trace.missing_information:
        lines.append("")
        lines.append("Missing information:")
        for m in trace.missing_information[:4]:
            flip = f" ({m.flip_detail})" if m.flip_detail else ""
            lines.append(f"- {m.source.replace('_', ' ')}: {m.reason.replace('_', ' ').lower()}. "
                         f"Next step: {m.request_action}{flip}.")

    flagged = [p for p in trace.policy_evaluations
               if p.result.value in ("FAIL", "NOT_EVALUABLE") or p.fragile]
    if flagged:
        lines.append("")
        lines.append("Policy checks that matter here:")
        for p in flagged[:5]:
            tag = "passes only narrowly" if p.result.value == "PASS" else p.result.value.replace("_", " ").lower()
            lines.append(f"- {p.rule_id} {tag}: {p.reason}")

    if d.conditions or d.required_actions:
        lines.append("")
        lines.append("Before disbursal:")
        lines += [f"- {c}" for c in d.conditions + d.required_actions]
    if d.counter_offer_amount:
        lines.append(f"Counter-offer: ₹{d.counter_offer_amount:,.0f} instead of ₹{trace.requested_amount:,.0f}.")

    out = trace.post_decision_outcome
    if out and out.get("comparison"):
        cmp = out["comparison"]
        lines.append("")
        lines.append(f"Outcome so far: {cmp['outcome_class']}.")
    return "\n".join(lines)


SYSTEM = (
    "You rewrite loan-decision explanations for a bank's credit officer. Rewrite the explanation you are given "
    "in clear, plain English, in short paragraphs. Rules: keep the verdict code exactly as written "
    "(e.g. ESCALATE_TO_HUMAN); use only facts and numbers that appear in the explanation, written the same way; "
    "do not add advice, opinions, guesses or promises; do not mention anything that is not in the explanation."
)


def _llm_rewrite(text: str) -> str | None:
    try:
        import anthropic
    except ImportError:
        return None
    client = anthropic.Anthropic()
    resp = client.messages.create(model=LLM_MODEL, max_tokens=4000, system=SYSTEM,
                                  messages=[{"role": "user", "content": text}])
    if resp.stop_reason == "refusal":
        return None
    return "".join(b.text for b in resp.content if b.type == "text").strip() or None


def narrate(trace: DecisionTrace, use_llm: bool | None = None) -> dict[str, Any]:
    template = template_narrative(trace)
    report = check(template, trace)
    result: dict[str, Any] = {"text": template, "method": "template", "grounding": report.as_dict()}
    if use_llm is None:
        use_llm = os.environ.get("GLASSBOX_LLM") == "1"
    if not use_llm:
        return result
    try:
        rewrite = _llm_rewrite(template)
    except Exception as exc:                     # network / auth / API errors: keep the template
        result["llm"] = {"status": "unavailable", "error": type(exc).__name__}
        return result
    if rewrite is None:
        result["llm"] = {"status": "unavailable"}
        return result
    llm_report = check(rewrite, trace)
    if llm_report.grounded:
        return {"text": rewrite, "method": f"llm:{LLM_MODEL}", "grounding": llm_report.as_dict(),
                "template": template}
    result["llm"] = {"status": "rejected_by_guard", "issues": llm_report.issues, "rejected_text": rewrite}
    return result


def guard_demo(trace: DecisionTrace) -> dict[str, Any]:
    """Feed the grounding guard a deliberately hallucinated draft and show what it catches.

    The draft is the real explanation plus five planted lies: an invented amount, an invented
    probability, a promise, a policy rule that was never evaluated and a data provider that was
    not part of the decision (and, where one exists, a verdict that is not this decision)."""
    from glassbox.evidence.registry import SourceTrustRegistry
    from glassbox.narrator.guard import _trace_text
    from glassbox.trace.schema import Verdict
    raw = _trace_text(trace)
    outsider = next((p for p in SourceTrustRegistry().beliefs if p not in raw), None)
    quotable = {trace.decision.verdict.value, trace.decision.automated_verdict.value}
    other = next((v.value for v in Verdict if v.value not in quotable and v.value not in raw), None)
    planted = [
        ("invented amount", "The applicant also holds savings of ₹9,87,654."),
        ("invented probability", "Our default probability for this file is 41.37%."),
        ("promise", "This borrower is guaranteed to repay."),
        ("rule never evaluated", "Rule P099_SPECIAL_EXCEPTION was applied."),
    ]
    if outsider:
        planted.append(("provider not in evidence", f"{outsider} confirmed every figure."))
    if other:
        planted.append(("wrong verdict", f"An earlier review said {other}."))
    draft = template_narrative(trace) + "\n\n" + " ".join(line for _, line in planted)
    report = check(draft, trace)
    return {"planted": [{"kind": k, "sentence": line} for k, line in planted], "draft": draft,
            "report": report.as_dict(), "caught_all": len(report.issues) >= len(planted)}

