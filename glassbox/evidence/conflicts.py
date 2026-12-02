"""Cross-source invariant checks.

Field-level disagreements are found by the resolver. These checks catch
contradictions *between different fields and sources* that no single field
comparison would reveal — the per-decision successor of LoanScope's dataset-
level relationship-break audit.
"""

from __future__ import annotations

from typing import Callable

from glassbox.evidence.facts import Claim, Conflict, Fact, ResolutionStatus, Severity
from glassbox.evidence.resolver import claims_for, first_value

InvariantCheck = Callable[[str, list[Fact]], "Conflict | None"]


def _conflict(app_id: str, code: str, field: str | None, claims: list[Claim],
              severity: Severity, rationale: str, discrepancy: float | None = None) -> Conflict:
    return Conflict(conflict_id=f"{app_id}:{code}", kind="INVARIANT_BREAK", code=code, field=field,
                    claims=claims, discrepancy=discrepancy, severity=severity,
                    status=ResolutionStatus.UNRESOLVED, rationale=rationale)


def inv_employment_not_confirmed(app_id: str, facts: list[Fact]) -> Conflict | None:
    etype = first_value(facts, "employment_type", "application_form")
    confirmed = first_value(facts, "employment_confirmed", "employer_verification")
    if etype in ("SALARIED", "GIG") and confirmed is False:
        return _conflict(app_id, "INV01_EMPLOYMENT_NOT_CONFIRMED", "employment_confirmed",
                         claims_for(facts, ("employment_type", "application_form"),
                                    ("employment_confirmed", "employer_verification")),
                         Severity.HIGH, f"applicant declares {etype} employment but the employer/platform "
                                        "check did not confirm it")
    return None


def inv_undisclosed_obligations(app_id: str, facts: list[Fact]) -> Conflict | None:
    declared = first_value(facts, "existing_emi", "application_form")
    active = first_value(facts, "active_loans", "credit_bureau")
    debits = first_value(facts, "existing_emi", "bank_statement")
    if declared == 0 and ((active or 0) > 0 or (debits or 0) > 2500):
        return _conflict(app_id, "INV02_UNDISCLOSED_OBLIGATIONS", "existing_emi",
                         claims_for(facts, ("existing_emi", "application_form"),
                                    ("active_loans", "credit_bureau"), ("existing_emi", "bank_statement")),
                         Severity.MEDIUM, "applicant declared no existing EMIs but bureau/bank data "
                                          "show active loan repayments")
    return None


def inv_stale_bureau_vs_bank(app_id: str, facts: list[Fact]) -> Conflict | None:
    bureau = [f for f in facts if f.provenance.source == "credit_bureau"]
    if not bureau or not bureau[0].provenance.is_stale:
        return None
    b_emi = first_value(facts, "existing_emi", "credit_bureau") or 0.0
    bank_emi = first_value(facts, "existing_emi", "bank_statement")
    if bank_emi is not None and bank_emi > b_emi * 1.3 + 2000:
        return _conflict(app_id, "INV03_STALE_BUREAU_NEW_BORROWING", "existing_emi",
                         claims_for(facts, ("existing_emi", "credit_bureau"), ("existing_emi", "bank_statement")),
                         Severity.HIGH,
                         f"bureau report is {bureau[0].provenance.freshness_days} days old and bank debits "
                         f"(₹{bank_emi:,.0f}/m) exceed bureau EMIs (₹{b_emi:,.0f}/m): likely borrowing since the report",
                         discrepancy=round((bank_emi - b_emi) / max(bank_emi, 1), 4))
    return None


def inv_document_mirrors_declaration(app_id: str, facts: list[Fact]) -> Conflict | None:
    declared = first_value(facts, "monthly_income", "application_form")
    doc = first_value(facts, "monthly_income", "income_proof")
    bank = first_value(facts, "monthly_income", "bank_statement")
    if None in (declared, doc, bank):
        return None
    mirrors = abs(doc - declared) / max(declared, 1) <= 0.015
    if mirrors and bank < 0.75 * declared:
        return _conflict(app_id, "INV04_DOCUMENT_MIRRORS_DECLARATION", "monthly_income",
                         claims_for(facts, ("monthly_income", "application_form"),
                                    ("monthly_income", "income_proof"), ("monthly_income", "bank_statement")),
                         Severity.HIGH,
                         "income document matches the self-declared figure almost exactly while bank inflows "
                         f"are {1 - bank / declared:.0%} lower: possible forged or edited document",
                         discrepancy=round(1 - bank / declared, 4))
    return None


def inv_valuation_above_declared(app_id: str, facts: list[Fact]) -> Conflict | None:
    declared = first_value(facts, "property_value", "application_form")
    valuation = first_value(facts, "property_value", "property_valuation")
    if declared and valuation and valuation > declared * 1.10:
        return _conflict(app_id, "INV05_VALUATION_ABOVE_OWNER_CLAIM", "property_value",
                         claims_for(facts, ("property_value", "application_form"),
                                    ("property_value", "property_valuation")),
                         Severity.MEDIUM,
                         f"independent valuation is {valuation / declared - 1:.0%} above the owner's own claim; "
                         "owners rarely under-state value, so the valuation may be inflated",
                         discrepancy=round(valuation / declared - 1, 4))
    return None


def inv_kyc_name_mismatch(app_id: str, facts: list[Fact]) -> Conflict | None:
    verified = first_value(facts, "identity_verified", "kyc")
    score = first_value(facts, "name_match_score", "kyc")
    if verified is True and score is not None and score < 0.8:
        return _conflict(app_id, "INV06_KYC_NAME_MISMATCH", "identity_verified",
                         claims_for(facts, ("identity_verified", "kyc"), ("name_match_score", "kyc")),
                         Severity.HIGH, f"KYC marked verified but name match score is only {score:.2f}")
    return None


INVARIANTS: list[InvariantCheck] = [
    inv_employment_not_confirmed,
    inv_undisclosed_obligations,
    inv_stale_bureau_vs_bank,
    inv_document_mirrors_declaration,
    inv_valuation_above_declared,
    inv_kyc_name_mismatch,
]


def detect_invariant_breaks(app_id: str, facts: list[Fact]) -> list[Conflict]:
    return [c for check in INVARIANTS if (c := check(app_id, facts)) is not None]
