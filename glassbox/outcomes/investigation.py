"""Post-decision investigations: where true values come from.

Real lenders learn the truth about a file in two ways: an *early-default
review* when a loan goes bad (documents re-verified, fraud checked) and a
*quality-control audit* of a random sample of performing loans (plus a desk
re-valuation of a sample of performing home loans, which checks only the valuer). Only those
investigations reveal what the applicant's income, obligations, employment
and identity really were — and therefore which provider was right.

In the simulator the findings come from the hidden ground truth; the engine
only ever sees them through this interface, and only for investigated files.
"""

from __future__ import annotations

import math
from typing import Any

from glassbox.evidence.ingest import FIELD_MAP
from glassbox.evidence.resolver import ABSOLUTE_FLOOR, tolerance_for

QC_AUDIT_RATE = 0.10
# Lenders also send a sample of performing home loans to a second, panel valuer for a desk re-valuation
# (a routine control on valuer quality). It establishes only the property's value.
VALUATION_RECHECK_RATE = 0.25
# chance a performing home loan's valuation is checked one way or the other (QC audit or re-valuation)
VALUATION_AUDIT_RATE = QC_AUDIT_RATE + (1 - QC_AUDIT_RATE) * VALUATION_RECHECK_RATE


def findings_from_truth(truth: dict[str, Any]) -> dict[str, Any]:
    """Field values established by an investigation (canonical field names)."""
    f = {
        "monthly_income": float(truth["true_monthly_income"]),
        "existing_emi": float(truth["true_existing_emi"]),
        "bureau_score": int(truth["true_bureau_score"]),
        "dpd_events_12m": int(truth["true_dpd_12m"]),
        "employment_confirmed": bool(truth["true_employed"]),
        "identity_verified": not bool(truth["identity_fraud"]),
        "bounce_count_6m": int(truth["true_bounces_6m"]),
    }
    pv = truth.get("true_property_value")
    if pv is not None and not (isinstance(pv, float) and math.isnan(pv)):
        f["property_value"] = float(pv)
    return f


def claim_is_correct(field: str, claimed: Any, true: Any, employment_type: str | None = None) -> bool | None:
    if claimed is None or true is None:
        return None
    if field == "bureau_score":
        return abs(float(claimed) - float(true)) <= 30
    if field in ("dpd_events_12m", "bounce_count_6m"):
        return int(claimed) == int(true)
    if isinstance(true, bool):
        return bool(claimed) == true
    if field in ("monthly_income", "existing_emi", "property_value"):
        c, t = float(claimed), float(true)
        if abs(c - t) <= ABSOLUTE_FLOOR.get(field, 0.0):
            return True
        return abs(c - t) / max(abs(c), abs(t), 1e-9) <= tolerance_for(field, employment_type)
    return None


def audit_provider_claims(records: list[dict[str, Any]], findings: dict[str, Any],
                          employment_type: str | None) -> list[dict[str, Any]]:
    """Compare every provider claim with the investigation findings."""
    out = []
    for r in records:
        if r["status"] != "RECEIVED":
            continue
        for raw, field in FIELD_MAP.get(r["source"], {}).items():
            if field not in findings or raw not in r["payload"]:
                continue
            ok = claim_is_correct(field, r["payload"][raw], findings[field], employment_type)
            if ok is None:
                continue
            out.append({"provider": r["provider"], "source": r["source"], "field": field,
                        "claimed": r["payload"][raw], "true": findings[field], "correct": ok})
    return out


def corrected_records(records: list[dict[str, Any]], findings: dict[str, Any],
                      providers: set[str] | None = None, fill_sources: set[str] | None = None,
                      as_of: str | None = None) -> list[dict[str, Any]]:
    """Records as they *should* have read: selected providers corrected to the
    findings, and selected missing sources filled in with the findings."""
    providers = providers or set()
    fill_sources = fill_sources or set()
    out = []
    for r in records:
        r2 = {**r, "payload": dict(r["payload"])}
        fill = r["status"] == "NOT_AVAILABLE" and r["source"] in fill_sources
        if (r["status"] == "RECEIVED" and r["provider"] in providers) or fill:
            for raw, field in FIELD_MAP.get(r["source"], {}).items():
                if field in findings:
                    r2["payload"][raw] = findings[field]
            if fill:  # a filled-in document is fresh as of the decision date
                r2["status"] = "RECEIVED"
                r2["observed_at"] = as_of
                r2["payload"].pop("reason", None)
            elif r["status"] == "RECEIVED" and as_of:
                r2["observed_at"] = as_of     # a corrected claim is also current
        out.append(r2)
    return out
