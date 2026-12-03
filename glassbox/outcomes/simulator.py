"""Simulate how post-decision outcomes reach the lender.

* Booked loans (approved, or approved by a human) report repayment after the
  6-month window (or at the month they go bad).
* Declined applicants are only seen via bureau shadow-tracking, for the share
  of the population that is trackable.
* Escalated / insufficient-evidence files go to a human underwriter who
  manually verifies documents: usually finds the truth, sometimes not.
* Every bad loan gets an early-default review; a random 10 % of performing
  loans get a QC audit, and a quarter of the remaining performing home loans
  get a desk re-valuation by a second valuer. Only these produce findings.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from glassbox.outcomes.comparator import Outcome
import math

from glassbox.outcomes.investigation import QC_AUDIT_RATE, VALUATION_RECHECK_RATE, findings_from_truth
from glassbox.trace.schema import DecisionTrace, Verdict

HUMAN_ACCURACY = 0.85          # chance the underwriter's manual verification gets it right
HUMAN_APPROVE_BELOW_PD = 0.12  # underwriter approves if the (manually verified) risk looks acceptable
DOCS_COMPLETED_RATE = 0.6      # INSUFFICIENT_EVIDENCE files where the applicant supplies the documents


class OutcomeSimulator:
    def __init__(self, truth: pd.DataFrame, seed: int = 7):
        self.truth = truth.set_index("application_id") if "application_id" in truth.columns else truth
        self.rng = np.random.default_rng(seed)

    def _row(self, app_id: str) -> dict[str, Any]:
        return {"application_id": app_id, **self.truth.loc[app_id].to_dict()}

    def observe(self, trace: DecisionTrace) -> Outcome:
        t = self._row(trace.application_id)
        v = trace.decision.verdict
        bad = bool(t["bad_6m"])
        when = t["outcome_date"]
        by, action, observation = "ENGINE", "BOOKED", "BOOKED_LOAN"

        if v in (Verdict.ESCALATE_TO_HUMAN, Verdict.INSUFFICIENT_EVIDENCE):
            if v == Verdict.INSUFFICIENT_EVIDENCE and self.rng.random() > DOCS_COMPLETED_RATE:
                return Outcome(trace_id=trace.trace_id, application_id=trace.application_id, observed_at=when,
                               observation="WITHDRAWN", final_decision_by="OPS", final_action="WITHDRAWN",
                               bad_6m=None, label="WITHDRAWN")
            by = "HUMAN"
            looks_ok = t["pd_true"] < HUMAN_APPROVE_BELOW_PD
            if self.rng.random() > HUMAN_ACCURACY:
                looks_ok = not looks_ok
            action = "BOOKED" if looks_ok else "DECLINED"
        elif not v.extends_credit:
            action = "DECLINED"

        if action == "DECLINED":
            if not bool(t["shadow_trackable"]):
                return Outcome(trace_id=trace.trace_id, application_id=trace.application_id, observed_at=when,
                               observation="NOT_TRACKABLE", final_decision_by=by, final_action="DECLINED",
                               bad_6m=None, label="DECLINED_UNTRACKED")
            observation = "SHADOW_BUREAU"

        investigated = action == "BOOKED" and (bad or self.rng.random() < QC_AUDIT_RATE)
        review = ("EARLY_DEFAULT_REVIEW" if bad else "QC_AUDIT") if investigated else None
        findings = findings_from_truth(t) if investigated else None
        pv = t.get("true_property_value")
        if (action == "BOOKED" and not investigated and pv is not None and not (isinstance(pv, float) and math.isnan(pv))
                and self.rng.random() < VALUATION_RECHECK_RATE):
            investigated, review, findings = True, "VALUATION_RECHECK", {"property_value": float(pv)}
        return Outcome(trace_id=trace.trace_id, application_id=trace.application_id, observed_at=when,
                       observation=observation, final_decision_by=by, final_action=action, bad_6m=bad,
                       label="WENT_BAD" if bad else "REPAID", investigated=investigated, review=review,
                       findings=findings)
