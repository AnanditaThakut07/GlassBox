"""Compare what the engine predicted with what actually happened."""

from __future__ import annotations

import math
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel

from glassbox.trace.schema import DecisionTrace, Verdict

OVERCONFIDENT_AT = 0.80


class OutcomeClass(str, Enum):
    CORRECT_APPROVE = "CORRECT_APPROVE"            # credit extended, borrower repaid
    FALSE_APPROVE = "FALSE_APPROVE"                # credit extended, borrower went bad
    CORRECT_REJECT = "CORRECT_REJECT"              # declined, shadow-tracked borrower went bad elsewhere
    FALSE_REJECT = "FALSE_REJECT"                  # declined, shadow-tracked borrower repaid elsewhere
    ESCALATION_SAVED = "ESCALATION_SAVED"          # engine would have approved a bad loan; human declined
    ESCALATION_RECOVERED = "ESCALATION_RECOVERED"  # engine would have declined a good borrower; human approved
    ESCALATION_CONFIRMED = "ESCALATION_CONFIRMED"  # human agreed with what the engine would have done
    HUMAN_MISS = "HUMAN_MISS"                      # escalated, human approved, loan went bad
    UNOBSERVED = "UNOBSERVED"


class Outcome(BaseModel):
    """A post-decision outcome observation (appended to the ledger)."""

    trace_id: str
    application_id: str
    observed_at: str
    observation: str                   # BOOKED_LOAN | SHADOW_BUREAU | WITHDRAWN | NOT_TRACKABLE
    final_decision_by: str             # ENGINE | HUMAN | OPS
    final_action: str                  # BOOKED | DECLINED | WITHDRAWN
    bad_6m: Optional[bool]             # None when the outcome cannot be observed
    label: str
    investigated: bool = False         # early-default review, QC audit or valuation re-check
    review: Optional[str] = None       # EARLY_DEFAULT_REVIEW | QC_AUDIT | VALUATION_RECHECK
    findings: Optional[dict[str, Any]] = None


class Comparison(BaseModel):
    trace_id: str
    verdict: Verdict
    automated_verdict: Verdict
    outcome_class: OutcomeClass
    actual_bad: Optional[bool]
    predicted_risk: float
    decision_confidence: float
    automated_correct: Optional[bool]   # was the engine's own call right?
    overconfident: bool
    risk_error: Optional[float]         # actual - predicted
    log_loss: Optional[float]


def automated_was_correct(automated: Verdict, bad: bool) -> bool:
    return (not bad) if automated.extends_credit else bad


def compare(trace: DecisionTrace, outcome: Outcome) -> Comparison:
    d, u = trace.decision, trace.uncertainty
    bad = outcome.bad_6m
    base = dict(trace_id=trace.trace_id, verdict=d.verdict, automated_verdict=d.automated_verdict,
                actual_bad=bad, predicted_risk=u.risk, decision_confidence=d.decision_confidence)
    if bad is None:
        return Comparison(**base, outcome_class=OutcomeClass.UNOBSERVED, automated_correct=None,
                          overconfident=False, risk_error=None, log_loss=None)

    auto_ok = automated_was_correct(d.automated_verdict, bad)
    escalated = d.verdict in (Verdict.ESCALATE_TO_HUMAN, Verdict.INSUFFICIENT_EVIDENCE)
    booked = outcome.final_action == "BOOKED"
    if not escalated:
        if d.verdict.extends_credit:
            cls = OutcomeClass.FALSE_APPROVE if bad else OutcomeClass.CORRECT_APPROVE
        else:
            cls = OutcomeClass.CORRECT_REJECT if bad else OutcomeClass.FALSE_REJECT
    elif booked and bad:
        cls = OutcomeClass.HUMAN_MISS
    elif not auto_ok and d.automated_verdict.extends_credit and not booked:
        cls = OutcomeClass.ESCALATION_SAVED
    elif not auto_ok and not d.automated_verdict.extends_credit and booked:
        cls = OutcomeClass.ESCALATION_RECOVERED
    else:
        cls = OutcomeClass.ESCALATION_CONFIRMED

    p = min(max(u.risk, 1e-6), 1 - 1e-6)
    return Comparison(**base, outcome_class=cls, automated_correct=auto_ok,
                      overconfident=(not auto_ok) and d.decision_confidence >= OVERCONFIDENT_AT,
                      risk_error=round(float(bad) - u.risk, 4),
                      log_loss=round(-math.log(p if bad else 1 - p), 4))
