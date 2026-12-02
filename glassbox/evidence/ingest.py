"""Turn raw provider records into provenance-tracked facts."""

from __future__ import annotations

from typing import Any

import pandas as pd

from glassbox.evidence.facts import Fact, Provenance
from glassbox.evidence.registry import SourceTrustRegistry

# provider payload key -> canonical field, per source
FIELD_MAP: dict[str, dict[str, str]] = {
    "application_form": {
        "declared_monthly_income": "monthly_income",
        "declared_existing_emi": "existing_emi",
        "employment_type": "employment_type",
        "employer_name": "employer_name",
        "age": "age",
        "city_tier": "city_tier",
        "declared_property_value": "property_value",
    },
    "credit_bureau": {
        "bureau_score": "bureau_score",
        "dpd_events_12m": "dpd_events_12m",
        "reported_existing_emi": "existing_emi",
        "enquiries_6m": "enquiries_6m",
        "active_loans": "active_loans",
    },
    "bank_statement": {
        "avg_monthly_inflow": "monthly_income",
        "emi_debits_monthly": "existing_emi",
        "bounce_count_6m": "bounce_count_6m",
        "months_covered": "statement_months",
    },
    "income_proof": {
        "verified_monthly_income": "monthly_income",
        "document_type": "income_document_type",
    },
    "employer_verification": {"employment_confirmed": "employment_confirmed"},
    "kyc": {"identity_verified": "identity_verified", "name_match_score": "name_match_score"},
    "property_valuation": {"valuation_amount": "property_value"},
}


def record_to_facts(record: dict[str, Any], as_of: str,
                    registry: SourceTrustRegistry) -> list[Fact]:
    if record["status"] != "RECEIVED":
        return []
    source, provider = record["source"], record["provider"]
    age = (pd.Timestamp(as_of) - pd.Timestamp(record["observed_at"])).days
    max_fresh = registry.max_fresh_days(source)
    stale = max_fresh is not None and age > max_fresh
    prov = Provenance(
        record_id=record["record_id"], source=source, provider=provider,
        observed_at=record["observed_at"], freshness_days=age, max_fresh_days=max_fresh,
        is_stale=stale, self_declared=registry.is_self_declared(source),
    )
    rel = registry.reliability(provider)
    eff = rel * (registry.stale_trust_factor if stale else 1.0)
    facts = []
    for raw_field, field in FIELD_MAP.get(source, {}).items():
        if raw_field not in record["payload"] or record["payload"][raw_field] is None:
            continue
        facts.append(Fact(
            fact_id=f"{record['application_id']}:{provider or source}:{raw_field}",
            field=field, value=record["payload"][raw_field], raw_field=raw_field,
            provenance=prov, source_reliability=round(rel, 4),
            effective_reliability=round(eff, 4),
        ))
    return facts
