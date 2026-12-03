"""Reconcile claims from several providers into one working value per field.

Numeric claims are grouped into clusters of mutually-consistent values. The
cluster backed by the most (freshness-adjusted) trust wins; self-declared
claims count for half because they are what the applicant *says*, not proof.
If the winning cluster is not clearly ahead, the field is UNRESOLVED and the
decision engine must treat it as a live conflict.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from glassbox.evidence.facts import (Claim, Conflict, Fact, ResolutionStatus, ResolvedField,
                                     Severity)

# relative tolerance within which two numeric claims "agree"
NUMERIC_TOLERANCE = {"monthly_income": 0.15, "existing_emi": 0.20, "property_value": 0.12}
ABSOLUTE_FLOOR = {"existing_emi": 2500.0}        # EMIs this close are the same story
SELF_DECLARED_WEIGHT = 0.5
RESOLUTION_MARGIN = 0.25

# which direction is "risk-averse" for each field
CONSERVATIVE = {"monthly_income": min, "existing_emi": max, "property_value": min}
SEVERITY_CUTS = {  # discrepancy -> severity
    "monthly_income": [(0.5, Severity.HIGH), (0.25, Severity.MEDIUM)],
    "existing_emi": [(0.6, Severity.HIGH), (0.3, Severity.MEDIUM)],
    "property_value": [(0.25, Severity.HIGH), (0.12, Severity.MEDIUM)],
}


def _weight(f: Fact) -> float:
    return f.effective_reliability * (SELF_DECLARED_WEIGHT if f.provenance.self_declared else 1.0)


# Self-employed and gig income is genuinely volatile month to month, so the
# same gap is less suspicious than for a salaried borrower.
INCOME_TOLERANCE_BY_EMPLOYMENT = {"SALARIED": 0.15, "SELF_EMPLOYED": 0.30, "GIG": 0.25}


def tolerance_for(field: str, employment_type: str | None = None) -> float:
    if field == "monthly_income" and employment_type in INCOME_TOLERANCE_BY_EMPLOYMENT:
        return INCOME_TOLERANCE_BY_EMPLOYMENT[employment_type]
    return NUMERIC_TOLERANCE[field]


def _agree(field: str, a: float, b: float, tol: float) -> bool:
    if abs(a - b) <= ABSOLUTE_FLOOR.get(field, 0.0):
        return True
    denom = max(abs(a), abs(b), 1e-9)
    return abs(a - b) / denom <= tol


def _clusters(field: str, facts: list[Fact], tol: float) -> list[list[Fact]]:
    ordered = sorted(facts, key=lambda f: float(f.value))
    clusters: list[list[Fact]] = []
    for f in ordered:
        if clusters and _agree(field, float(clusters[-1][0].value), float(f.value), tol):
            clusters[-1].append(f)
        else:
            clusters.append([f])
    return clusters


def _cluster_value(cluster: list[Fact]) -> float:
    verified = [f for f in cluster if not f.provenance.self_declared] or cluster
    w = sum(f.effective_reliability for f in verified)
    return round(sum(float(f.value) * f.effective_reliability for f in verified) / w, 2)


def _noisy_or(cluster: list[Fact]) -> float:
    p_all_wrong = 1.0
    for f in cluster:
        p_all_wrong *= 1 - _weight(f)
    return min(0.99, 1 - p_all_wrong)


def _bump(sev: Severity) -> Severity:
    order = list(Severity)
    return order[min(order.index(sev) + 1, len(order) - 1)]


# Fields outside NUMERIC_TOLERANCE: numeric ones agree within an absolute gap, the rest must match exactly.
ABSOLUTE_TOLERANCE = {"bureau_score": 30.0, "dpd_events_12m": 0.0, "bounce_count_6m": 1.0, "enquiries_6m": 1.0}
# risk-averse reading for those fields
CONSERVATIVE_OTHER = {"bureau_score": min, "dpd_events_12m": max, "bounce_count_6m": max, "enquiries_6m": max,
                      "employment_confirmed": lambda vs: False if False in vs else vs[0],
                      "identity_verified": lambda vs: False if False in vs else vs[0]}
HIGH_STAKES = {"identity_verified", "employment_confirmed", "dpd_events_12m"}


def _other_conflict(application_id: str, field: str, fs: list[Fact]) -> tuple[ResolvedField, Conflict | None]:
    """Multi-source field without a relative tolerance: group equal (or nearly equal) claims, weigh them."""
    tol = ABSOLUTE_TOLERANCE.get(field)
    groups: list[list[Fact]] = []
    for f in sorted(fs, key=lambda f: str(f.value)):
        for g in groups:
            a, b = g[0].value, f.value
            same = (abs(float(a) - float(b)) <= tol) if tol is not None and _is_num(a) and _is_num(b) else a == b
            if same:
                g.append(f)
                break
        else:
            groups.append([f])
    values = [f.value for f in fs]
    pick = CONSERVATIVE_OTHER.get(field)
    conservative = pick(values) if pick else max(fs, key=_weight).value
    scored = sorted(((sum(_weight(f) for f in g), g) for g in groups), key=lambda t: t[0], reverse=True)
    best_score, best = scored[0]
    best_fact = max(best, key=_weight)
    if len(groups) == 1:
        return ResolvedField(field=field, value=best_fact.value, status=ResolutionStatus.AGREED,
                             supporting_fact_ids=[f.fact_id for f in best], conservative_value=conservative,
                             belief_confidence=round(_noisy_or(best), 4),
                             rationale=f"{len(best)} sources agree"), None
    second = scored[1][0]
    margin = (best_score - second) / (best_score + second)
    status = ResolutionStatus.RESOLVED if margin >= RESOLUTION_MARGIN else ResolutionStatus.UNRESOLVED
    total = sum(sc for sc, _ in scored)
    rationale = (f"{len(groups)} incompatible claims; {best_fact.provenance.provider} side carries "
                 f"{best_score / total:.0%} of trust weight (margin {margin:.2f})")
    winners = {f.fact_id for f in best}
    rf = ResolvedField(field=field, value=best_fact.value, status=status, supporting_fact_ids=sorted(winners),
                       rejected_fact_ids=sorted(f.fact_id for f in fs if f.fact_id not in winners),
                       conservative_value=conservative, belief_confidence=round(best_score / total, 4),
                       rationale=rationale)
    sev = Severity.HIGH if field in HIGH_STAKES else Severity.MEDIUM
    if status == ResolutionStatus.UNRESOLVED:
        sev = _bump(sev)
    nums = [float(v) for v in values if _is_num(v)]
    disc = (max(nums) - min(nums)) / max(abs(max(nums)), 1e-9) if len(nums) == len(values) and nums else 1.0
    return rf, Conflict(
        conflict_id=f"{application_id}:CNF:{field}", kind="SOURCE_DISAGREEMENT", code=f"CNF_{field.upper()}",
        field=field, claims=[Claim(fact_id=f.fact_id, provider=f.provenance.provider, value=f.value,
                                   effective_reliability=f.effective_reliability) for f in fs],
        discrepancy=round(min(disc, 1.0), 4), severity=sev, status=status,
        chosen_provider=best_fact.provenance.provider if status == ResolutionStatus.RESOLVED else None,
        rationale=rationale)


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def resolve_fields(application_id: str, facts: list[Fact],
                   employment_type: str | None = None) -> tuple[dict[str, ResolvedField], list[Conflict]]:
    by_field: dict[str, list[Fact]] = defaultdict(list)
    for f in facts:
        by_field[f.field].append(f)

    resolved: dict[str, ResolvedField] = {}
    conflicts: list[Conflict] = []

    for field, fs in by_field.items():
        if len(fs) > 1 and field not in NUMERIC_TOLERANCE:
            rf, conflict = _other_conflict(application_id, field, fs)
            resolved[field] = rf
            if conflict is not None:
                conflicts.append(conflict)
            continue
        if len(fs) == 1:
            # single-source field: take the claim
            best = max(fs, key=_weight)
            resolved[field] = ResolvedField(
                field=field, value=best.value,
                status=ResolutionStatus.SINGLE_SOURCE if len(fs) == 1 else ResolutionStatus.AGREED,
                supporting_fact_ids=[best.fact_id], conservative_value=best.value,
                belief_confidence=round(min(0.99, best.effective_reliability), 4),
                rationale=f"single source: {best.provenance.provider}",
            )
            continue

        tol = tolerance_for(field, employment_type)
        clusters = _clusters(field, fs, tol)
        values = [float(f.value) for f in fs]
        conservative = CONSERVATIVE[field](values)
        if len(clusters) == 1:
            c = clusters[0]
            resolved[field] = ResolvedField(
                field=field, value=_cluster_value(c), status=ResolutionStatus.AGREED,
                supporting_fact_ids=[f.fact_id for f in c], conservative_value=conservative,
                belief_confidence=round(_noisy_or(c), 4),
                rationale=f"{len(c)} sources agree within {int(tol * 100)}%",
            )
            continue

        scored = sorted(((sum(_weight(f) for f in c), c) for c in clusters), key=lambda t: t[0], reverse=True)
        (best_score, best), (second_score, _) = scored[0], scored[1]
        total = sum(s for s, _ in scored)
        margin = (best_score - second_score) / (best_score + second_score)
        status = ResolutionStatus.RESOLVED if margin >= RESOLUTION_MARGIN else ResolutionStatus.UNRESOLVED
        winners = {f.fact_id for f in best}
        best_provider = max(best, key=_weight).provenance.provider
        rationale = (f"{len(clusters)} incompatible groups of claims; "
                     f"{'+'.join(str(f.provenance.provider) for f in best)} carry "
                     f"{best_score / total:.0%} of trust weight (margin {margin:.2f})")
        resolved[field] = ResolvedField(
            field=field, value=_cluster_value(best), status=status,
            supporting_fact_ids=sorted(winners),
            rejected_fact_ids=sorted(f.fact_id for f in fs if f.fact_id not in winners),
            conservative_value=conservative, belief_confidence=round(best_score / total, 4),
            rationale=rationale,
        )

        discrepancy = (max(values) - min(values)) / max(max(values), 1e-9)
        sev = Severity.LOW
        for cut, s in SEVERITY_CUTS[field]:
            if discrepancy >= cut:
                sev = s
                break
        if status == ResolutionStatus.UNRESOLVED:
            sev = _bump(sev)
        conflicts.append(Conflict(
            conflict_id=f"{application_id}:CNF:{field}",
            kind="SOURCE_DISAGREEMENT", code=f"CNF_{field.upper()}", field=field,
            claims=[Claim(fact_id=f.fact_id, provider=f.provenance.provider, value=f.value,
                          effective_reliability=f.effective_reliability) for f in fs],
            discrepancy=round(discrepancy, 4), severity=sev, status=status,
            chosen_provider=best_provider if status == ResolutionStatus.RESOLVED else None,
            rationale=rationale,
        ))
    return resolved, conflicts


def claims_for(facts: list[Fact], *field_sources: tuple[str, str]) -> list[Claim]:
    """Helper: collect claims for (field, source) pairs, skipping absent ones."""
    out = []
    for field, source in field_sources:
        for f in facts:
            if f.field == field and f.provenance.source == source:
                out.append(Claim(fact_id=f.fact_id, provider=f.provenance.provider, value=f.value,
                                 effective_reliability=f.effective_reliability))
    return out


def first_value(facts: list[Fact], field: str, source: str) -> Any:
    for f in facts:
        if f.field == field and f.provenance.source == source:
            return f.value
    return None
