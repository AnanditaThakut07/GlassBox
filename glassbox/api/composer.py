"""Build an application and its provider records from a few friendly inputs.

Powers the website's "build an applicant" form: a reviewer can create a clean
file, then inject the problems real underwriting faces — an inflated payslip,
a missing bank statement, an unconfirmed employer, an over-optimistic valuer —
and watch how the engine's evidence, confidence and verdict respond.
"""

from __future__ import annotations

import hashlib
from typing import Any, Optional

from pydantic import BaseModel, Field

from glassbox.world.generator import emi


class ApplicantSpec(BaseModel):
    product: str = Field("PERSONAL", pattern="^(PERSONAL|HOME)$")
    requested_amount: float = Field(500000, gt=0, le=5e8)
    tenure_months: int = Field(36, ge=6, le=360)
    interest_rate: float = Field(13.0, gt=0, le=40)
    application_date: str = "2025-03-15"
    employment_type: str = Field("SALARIED", pattern="^(SALARIED|SELF_EMPLOYED|GIG)$")
    age: int = Field(34, ge=18, le=80)
    city_tier: int = Field(1, ge=1, le=3)
    declared_monthly_income: float = Field(90000, gt=0)
    existing_emi: float = Field(8000, ge=0)
    hidden_emi: float = Field(0, ge=0, description="EMIs the applicant leaves off the form; the bureau and bank still see them")
    # evidence the lender receives (None = source not available)
    bureau_score: Optional[int] = Field(760, ge=300, le=900)
    bureau_provider: str = "bureau_alpha"
    dpd_events_12m: int = Field(0, ge=0, le=24)
    enquiries_6m: int = Field(1, ge=0, le=30)
    bank_statement: bool = True
    bank_inflow: Optional[float] = None            # default: matches declared income
    bounce_count_6m: int = Field(0, ge=0, le=30)
    income_proof_provider: Optional[str] = "payroll_api"   # payroll_api | salary_slip_upload | itr_parser | None
    verified_monthly_income: Optional[float] = None         # default: matches declared income
    employer_confirmed: Optional[bool] = True               # None = verification not available
    kyc_verified: Optional[bool] = True
    declared_property_value: Optional[float] = None
    valuer: str = "valuer_north"
    valuation_amount: Optional[float] = None
    # the hidden truth an investigation would establish (default: the bank statement / valuer are honest)
    true_monthly_income: Optional[float] = None
    true_property_value: Optional[float] = None


def investigation_findings(spec: ApplicantSpec, records: list[dict[str, Any]]) -> dict[str, Any]:
    """What a post-default investigation of this built applicant would establish.

    The builder knows what it faked: an inflated payslip claims more than the bank statement shows,
    so the truth is the bank inflow unless given explicitly. Same canonical fields as the synthetic world."""
    s = spec
    income = s.true_monthly_income or (s.bank_inflow if s.bank_inflow is not None and s.bank_statement
                                       else s.declared_monthly_income)
    f: dict[str, Any] = {"monthly_income": float(income), "existing_emi": float(s.existing_emi + s.hidden_emi),
                         "bounce_count_6m": int(s.bounce_count_6m),
                         "employment_confirmed": True if s.employer_confirmed is None else bool(s.employer_confirmed),
                         "identity_verified": True if s.kyc_verified is None else bool(s.kyc_verified)}
    if s.bureau_score is not None:
        f["bureau_score"] = int(s.bureau_score)
        f["dpd_events_12m"] = int(s.dpd_events_12m)
    if s.product == "HOME":
        val = next((r["payload"].get("valuation_amount") for r in records if r["source"] == "property_valuation"
                    and r["status"] == "RECEIVED"), None)
        if s.true_property_value or val:
            f["property_value"] = float(s.true_property_value or val)
    return f


EMPLOYER_PROVIDER = {"SALARIED": "hr_verify_api", "SELF_EMPLOYED": "manual_call", "GIG": "gig_platform_api"}


def compose(spec: ApplicantSpec) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    s = spec
    digest = hashlib.sha256(s.model_dump_json().encode()).hexdigest()[:8].upper()
    app_id = f"WEB-{digest}"
    seen = s.application_date
    obs = (lambda days: (__import__("pandas").Timestamp(seen) - __import__("pandas").Timedelta(days=days))
           .strftime("%Y-%m-%d"))
    app = {"application_id": app_id, "split": "web", "cohort": seen[:7], "live_month_index": -1,
           "application_date": seen, "product": s.product, "requested_amount": s.requested_amount,
           "tenure_months": s.tenure_months, "interest_rate": s.interest_rate,
           "new_emi": round(emi(s.requested_amount, s.interest_rate, s.tenure_months), 0)}

    def rec(source: str, provider: str | None, payload: dict, status: str = "RECEIVED", age_days: int = 5):
        return {"record_id": f"R-{app_id}-{source}", "application_id": app_id, "source": source,
                "provider": provider, "status": status,
                "observed_at": obs(age_days) if status == "RECEIVED" else None, "payload": payload}

    form = {"declared_monthly_income": s.declared_monthly_income, "declared_existing_emi": s.existing_emi,
            "employment_type": s.employment_type, "employer_name": "EMP-WEB", "age": s.age,
            "city_tier": s.city_tier}
    if s.product == "HOME":
        form["declared_property_value"] = s.declared_property_value or round(s.requested_amount / 0.7, -3)
    records = [rec("application_form", "application_form", form, age_days=0)]

    if s.bureau_score is None:
        records.append(rec("credit_bureau", s.bureau_provider, {"reason": "NO_HIT"}, "NOT_AVAILABLE"))
    else:
        records.append(rec("credit_bureau", s.bureau_provider, {
            "bureau_score": s.bureau_score, "dpd_events_12m": s.dpd_events_12m,
            "reported_existing_emi": s.existing_emi + s.hidden_emi, "enquiries_6m": s.enquiries_6m,
            "active_loans": (1 if s.existing_emi else 0) + (1 if s.hidden_emi else 0)}))

    if s.bank_statement:
        records.append(rec("bank_statement", "aa_gateway_1", {
            "avg_monthly_inflow": s.bank_inflow if s.bank_inflow is not None else s.declared_monthly_income * 1.02,
            "emi_debits_monthly": s.existing_emi + s.hidden_emi, "bounce_count_6m": s.bounce_count_6m, "months_covered": 6}))
    else:
        records.append(rec("bank_statement", "aa_gateway_1", {"reason": "CONSENT_NOT_GRANTED"}, "NOT_AVAILABLE"))

    if s.income_proof_provider:
        doc = {"payroll_api": "PAYROLL", "salary_slip_upload": "SALARY_SLIP", "itr_parser": "ITR"}.get(
            s.income_proof_provider, "OTHER")
        records.append(rec("income_proof", s.income_proof_provider, {
            "verified_monthly_income": s.verified_monthly_income if s.verified_monthly_income is not None
            else s.declared_monthly_income, "document_type": doc}))
    else:
        records.append(rec("income_proof", None, {"reason": "NOT_SUBMITTED"}, "NOT_AVAILABLE"))

    emp_provider = EMPLOYER_PROVIDER[s.employment_type]
    if s.employer_confirmed is None:
        records.append(rec("employer_verification", emp_provider, {"reason": "NO_RESPONSE"}, "NOT_AVAILABLE"))
    else:
        records.append(rec("employer_verification", emp_provider, {"employment_confirmed": s.employer_confirmed}))

    if s.kyc_verified is None:
        records.append(rec("kyc", "ekyc_service", {"reason": "SERVICE_TIMEOUT"}, "NOT_AVAILABLE"))
    else:
        records.append(rec("kyc", "ekyc_service", {"identity_verified": s.kyc_verified,
                                                   "name_match_score": 0.97 if s.kyc_verified else 0.41}))

    if s.product == "HOME":
        value = s.valuation_amount or form["declared_property_value"]
        records.append(rec("property_valuation", s.valuer, {"valuation_amount": value}))
    else:
        records.append(rec("property_valuation", None, {"reason": "UNSECURED_PRODUCT"}, "NOT_APPLICABLE"))
    return app, records
