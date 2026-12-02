"""Helpers to hand-craft applications and provider records for tests and demos."""

from __future__ import annotations

from typing import Any


def make_app(app_id: str = "APPT0001", product: str = "PERSONAL", date: str = "2024-06-15",
             amount: float = 500000, tenure: int = 36, rate: float = 13.0, new_emi: float = 16850) -> dict[str, Any]:
    return {"application_id": app_id, "split": "live", "cohort": date[:7], "live_month_index": 5,
            "application_date": date, "product": product, "requested_amount": amount,
            "tenure_months": tenure, "interest_rate": rate, "new_emi": new_emi}


def rec(app_id: str, source: str, provider: str | None, payload: dict | None = None,
        status: str = "RECEIVED", observed_at: str | None = "2024-06-10", n: int = 0) -> dict[str, Any]:
    return {"record_id": f"R-{app_id}-{source}-{n}", "application_id": app_id, "source": source,
            "provider": provider, "status": status,
            "observed_at": observed_at if status == "RECEIVED" else None, "payload": payload or {}}


def clean_records(app_id: str = "APPT0001", income: float = 80000, emi: float = 10000,
                  employment: str = "SALARIED", product: str = "PERSONAL", **overrides) -> list[dict[str, Any]]:
    """A fully consistent, fully documented salaried applicant."""
    form = {"declared_monthly_income": income, "declared_existing_emi": emi, "employment_type": employment,
            "employer_name": "EMP-1234", "age": 34, "city_tier": 1}
    form.update(overrides.pop("form", {}))
    recs = {
        "application_form": rec(app_id, "application_form", "application_form", form, observed_at="2024-06-15"),
        "credit_bureau": rec(app_id, "credit_bureau", "bureau_alpha",
                             {"bureau_score": 760, "dpd_events_12m": 0, "reported_existing_emi": emi,
                              "enquiries_6m": 1, "active_loans": 1 if emi else 0}),
        "bank_statement": rec(app_id, "bank_statement", "aa_gateway_1",
                              {"avg_monthly_inflow": income * 1.02, "emi_debits_monthly": emi,
                               "bounce_count_6m": 0, "months_covered": 6}),
        "income_proof": rec(app_id, "income_proof", "payroll_api",
                            {"verified_monthly_income": income, "document_type": "PAYROLL"}),
        "employer_verification": rec(app_id, "employer_verification", "hr_verify_api",
                                     {"employment_confirmed": True}),
        "kyc": rec(app_id, "kyc", "ekyc_service", {"identity_verified": True, "name_match_score": 0.97}),
        "property_valuation": rec(app_id, "property_valuation", None, {"reason": "UNSECURED_PRODUCT"},
                                  status="NOT_APPLICABLE"),
    }
    for source, value in overrides.items():
        recs[source] = value
    return list(recs.values())
