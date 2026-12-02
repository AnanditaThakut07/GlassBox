"""Model features built from resolved evidence.

Missing evidence stays missing (NaN) and gets an explicit indicator, so the
model — and the audit trail — can see the difference between "zero" and
"we don't know". Every feature declares its *lineage*: the canonical evidence
fields it is computed from. That lineage is how SHAP weights are pushed back
onto individual facts and providers.
"""

from __future__ import annotations

import math
from typing import Any

from glassbox.evidence.facts import EvidenceBundle, ResolutionStatus

NAN = float("nan")

# feature -> evidence fields it depends on ("@app" = lender's own loan terms)
FEATURE_LINEAGE: dict[str, list[str]] = {
    "monthly_income": ["monthly_income"],
    "foir": ["monthly_income", "existing_emi", "@app.new_emi"],
    "loan_to_income": ["monthly_income", "@app.requested_amount"],
    "existing_emi": ["existing_emi"],
    "bureau_score": ["bureau_score"],
    "dpd_events_12m": ["dpd_events_12m"],
    "enquiries_6m": ["enquiries_6m"],
    "active_loans": ["active_loans"],
    "bounce_count_6m": ["bounce_count_6m"],
    "employment_salaried": ["employment_type"],
    "employment_gig": ["employment_type"],
    "employment_confirmed": ["employment_confirmed"],
    "identity_verified": ["identity_verified"],
    "ltv": ["property_value", "@app.requested_amount"],
    "is_home_loan": ["@app.product"],
    "age": ["age"],
    "city_tier": ["city_tier"],
    "interest_rate": ["@app.interest_rate"],
    "tenure_months": ["@app.tenure_months"],
    "bureau_missing": ["bureau_score"],
    "bank_statement_missing": ["bounce_count_6m"],
    "income_proof_missing": ["monthly_income"],
    "income_unresolved": ["monthly_income"],
    "income_gap_vs_declared": ["monthly_income"],
    "n_conflicts_high": ["@evidence.conflicts"],
    "n_missing_high": ["@evidence.missing"],
}
FEATURES = list(FEATURE_LINEAGE)

SEVERE = {"HIGH", "CRITICAL"}


def _num(v: Any) -> float:
    if v is None:
        return NAN
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    try:
        return float(v)
    except (TypeError, ValueError):
        return NAN


def build_features(app: dict[str, Any], ev: EvidenceBundle,
                   overrides: dict[str, Any] | None = None) -> dict[str, float]:
    """Compute the feature vector. ``overrides`` replaces resolved field values
    (used by value-of-information and counterfactual attribution)."""
    overrides = overrides or {}

    def val(field: str) -> Any:
        if field in overrides:
            return overrides[field]
        return ev.value(field)

    income = _num(val("monthly_income"))
    emi = _num(val("existing_emi"))
    new_emi = _num(app["new_emi"])
    prop = _num(val("property_value"))
    unavailable = set(ev.unavailable_sources)

    foir = (0.0 if math.isnan(emi) else emi) + new_emi
    foir = foir / income if income and not math.isnan(income) else NAN
    declared = next((f.value for f in ev.facts
                     if f.field == "monthly_income" and f.provenance.source == "application_form"), None)
    gap = (1 - income / declared) if declared and not math.isnan(income) else NAN
    income_rf = ev.resolved.get("monthly_income")
    employment = val("employment_type")

    return {
        "monthly_income": income,
        "foir": foir,
        "loan_to_income": _num(app["requested_amount"]) / (income * 12) if income and not math.isnan(income) else NAN,
        "existing_emi": emi,
        "bureau_score": _num(val("bureau_score")),
        "dpd_events_12m": _num(val("dpd_events_12m")),
        "enquiries_6m": _num(val("enquiries_6m")),
        "active_loans": _num(val("active_loans")),
        "bounce_count_6m": _num(val("bounce_count_6m")),
        "employment_salaried": 1.0 if employment == "SALARIED" else 0.0,
        "employment_gig": 1.0 if employment == "GIG" else 0.0,
        "employment_confirmed": _num(val("employment_confirmed")),
        "identity_verified": _num(val("identity_verified")),
        "ltv": _num(app["requested_amount"]) / prop if app["product"] == "HOME" and prop and not math.isnan(prop) else NAN,
        "is_home_loan": 1.0 if app["product"] == "HOME" else 0.0,
        "age": _num(val("age")),
        "city_tier": _num(val("city_tier")),
        "interest_rate": _num(app["interest_rate"]),
        "tenure_months": _num(app["tenure_months"]),
        "bureau_missing": 1.0 if "credit_bureau" in unavailable and "bureau_score" not in overrides else 0.0,
        "bank_statement_missing": 1.0 if "bank_statement" in unavailable and "bounce_count_6m" not in overrides else 0.0,
        "income_proof_missing": 1.0 if "income_proof" in unavailable and "monthly_income" not in overrides else 0.0,
        "income_unresolved": 1.0 if (income_rf is not None and income_rf.status == ResolutionStatus.UNRESOLVED
                                     and "monthly_income" not in overrides) else 0.0,
        "income_gap_vs_declared": gap,
        "n_conflicts_high": float(sum(1 for c in ev.conflicts if c.severity.value in SEVERE)),
        "n_missing_high": float(sum(1 for m in ev.missing if m.severity.value in SEVERE)),
    }
