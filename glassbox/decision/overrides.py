"""What-if evidence: replace resolved values as if the gap/conflict were closed.

Used for value-of-information ("would this missing document change the
verdict?") and for counterfactual error attribution ("would the decision have
been right if we had believed the other source?").
"""

from __future__ import annotations

from typing import Any

from glassbox.evidence.facts import EvidenceBundle, ResolutionStatus, ResolvedField

# evidence field -> sources whose absence it represents
FIELD_SOURCES: dict[str, set[str]] = {
    "bureau_score": {"credit_bureau"},
    "dpd_events_12m": {"credit_bureau"},
    "monthly_income": {"income_proof", "bank_statement"},
    "bounce_count_6m": {"bank_statement"},
    "employment_confirmed": {"employer_verification"},
    "identity_verified": {"kyc"},
    "property_value": {"property_valuation"},
    "existing_emi": set(),
}


def with_overrides(ev: EvidenceBundle, overrides: dict[str, Any]) -> EvidenceBundle:
    ev2 = ev.model_copy(deep=True)
    closed_sources: set[str] = set()
    for field, value in overrides.items():
        prev = ev2.resolved.get(field)
        ev2.resolved[field] = ResolvedField(
            field=field, value=value, status=ResolutionStatus.SINGLE_SOURCE,
            supporting_fact_ids=prev.supporting_fact_ids if prev else [],
            conservative_value=value, belief_confidence=0.99,
            rationale=f"hypothetical override (was {prev.value if prev else 'missing'})")
        closed_sources |= FIELD_SOURCES.get(field, set())
    ev2.conflicts = [c for c in ev2.conflicts if c.field not in overrides]
    ev2.missing = [m for m in ev2.missing if m.field not in overrides and m.source not in closed_sources]
    ev2.unavailable_sources = [s for s in ev2.unavailable_sources if s not in closed_sources]
    return ev2
