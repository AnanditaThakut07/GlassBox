"""Assemble the full evidence picture for one application."""

from __future__ import annotations

from typing import Any

from glassbox.evidence.conflicts import detect_invariant_breaks
from glassbox.evidence.facts import EvidenceBundle
from glassbox.evidence.ingest import record_to_facts
from glassbox.evidence.missing import detect_missing
from glassbox.evidence.registry import SourceTrustRegistry
from glassbox.evidence.resolver import first_value, resolve_fields


def build_evidence(app: dict[str, Any], records: list[dict[str, Any]],
                   registry: SourceTrustRegistry, as_of: str | None = None) -> EvidenceBundle:
    as_of = as_of or app["application_date"]
    app_id = app["application_id"]
    facts = [f for r in records for f in record_to_facts(r, as_of, registry)]
    employment = first_value(facts, "employment_type", "application_form")
    resolved, conflicts = resolve_fields(app_id, facts, employment)
    conflicts += detect_invariant_breaks(app_id, facts)
    conflicts.sort(key=lambda c: c.severity.rank, reverse=True)
    missing = detect_missing(app, records, facts, employment)
    unavailable = sorted(r["source"] for r in records if r["status"] == "NOT_AVAILABLE")
    return EvidenceBundle(application_id=app_id, as_of=as_of, facts=facts, resolved=resolved,
                          conflicts=conflicts, missing=missing, unavailable_sources=unavailable)
