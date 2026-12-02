"""Per-decision missing-information detection.

Instead of silently imputing (LoanScope's ``fillna(0)``), every absent or stale
piece of required evidence becomes an explicit :class:`MissingItem` with the
requirement it violates and the concrete action that would close the gap.
Whether the gap could actually change the decision (value of information) is
computed later by the decision engine.
"""

from __future__ import annotations

from typing import Any

from glassbox.evidence.facts import Fact, MissingItem, Severity

REQUEST_ACTIONS = {
    "kyc": "Re-run eKYC or schedule a video-KYC session",
    "credit_bureau": "No bureau hit: request 12-month bank statement and alternate credit data",
    "bank_statement": "Request account-aggregator consent for a 6-month bank statement",
    "income_proof": "Request latest salary slips / ITR or payroll verification",
    "employer_verification": "Trigger HR verification or a recorded employer call",
    "property_valuation": "Schedule a technical valuation site visit",
}
STALE_ACTIONS = {
    "credit_bureau": "Pull a fresh bureau report (current one predates the freshness window)",
    "bank_statement": "Refresh the bank statement via account aggregator",
    "income_proof": "Request a more recent income document",
    "employer_verification": "Re-verify employment",
    "property_valuation": "Order a fresh valuation",
}


def detect_missing(app: dict[str, Any], records: list[dict[str, Any]], facts: list[Fact],
                   employment_type: str | None) -> list[MissingItem]:
    app_id = app["application_id"]
    status = {r["source"]: r for r in records}
    received = {s for s, r in status.items() if r["status"] == "RECEIVED"}
    items: list[MissingItem] = []

    def add(source: str, req: str, sev: Severity, field: str | None = None, action: str | None = None):
        rec = status.get(source)
        reason = (rec or {}).get("payload", {}).get("reason", "NOT_PROVIDED") if rec else "NOT_PROVIDED"
        items.append(MissingItem(
            missing_id=f"{app_id}:MISS:{source}", source=source, field=field, reason=reason,
            required_by=req, severity=sev, request_action=action or REQUEST_ACTIONS[source]))

    if "kyc" not in received:
        add("kyc", "REQ_KYC", Severity.CRITICAL, "identity_verified")
    if "credit_bureau" not in received:
        add("credit_bureau", "REQ_BUREAU", Severity.HIGH, "bureau_score")
    if "income_proof" not in received and "bank_statement" not in received:
        add("income_proof", "REQ_INCOME_EVIDENCE", Severity.CRITICAL, "monthly_income")
        add("bank_statement", "REQ_INCOME_EVIDENCE", Severity.CRITICAL, "monthly_income")
    else:
        if "bank_statement" not in received:
            sev = Severity.HIGH if employment_type in ("SELF_EMPLOYED", "GIG") else Severity.MEDIUM
            add("bank_statement", "REQ_BANK_STATEMENT", sev, "monthly_income")
        if "income_proof" not in received:
            add("income_proof", "REQ_INCOME_PROOF", Severity.MEDIUM, "monthly_income")
    if employment_type in ("SALARIED", "GIG") and "employer_verification" not in received:
        add("employer_verification", "REQ_EMPLOYMENT", Severity.MEDIUM, "employment_confirmed")
    if app.get("product") == "HOME" and "property_valuation" not in received:
        add("property_valuation", "REQ_VALUATION", Severity.CRITICAL, "property_value")

    # Stale evidence is evidence we cannot fully rely on
    seen: set[str] = set()
    for f in facts:
        p = f.provenance
        if p.is_stale and p.source not in seen and p.source in STALE_ACTIONS:
            seen.add(p.source)
            items.append(MissingItem(
                missing_id=f"{app_id}:STALE:{p.source}", source=p.source, field=None,
                reason=f"STALE_{p.freshness_days}D", required_by="REQ_FRESHNESS",
                severity=Severity.HIGH if p.source == "credit_bureau" else Severity.MEDIUM,
                request_action=STALE_ACTIONS[p.source]))
    return items
