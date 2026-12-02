"""Push model explanations back onto evidence.

SHAP says "FOIR raised risk by +0.6 log-odds". An auditor needs: *which facts,
from which providers* produced that FOIR. Using feature lineage, each feature's
contribution is split across the evidence fields it depends on, and each
field's share across the facts that support its resolved value (by trust).
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from glassbox.evidence.facts import EvidenceBundle
from glassbox.model.features import FEATURE_LINEAGE


def attribute_to_evidence(contributions: list[dict[str, Any]], ev: EvidenceBundle) -> list[dict[str, Any]]:
    """Return per-fact signed weights (log-odds) with the features they flowed through."""
    weights: dict[str, float] = defaultdict(float)
    via: dict[str, set[str]] = defaultdict(set)
    meta: dict[str, dict[str, Any]] = {}

    for c in contributions:
        lineage = FEATURE_LINEAGE.get(c["feature"], [])
        if not lineage or c["contribution"] == 0:
            continue
        share = c["contribution"] / len(lineage)
        for field in lineage:
            if field.startswith("@"):
                key = field  # loan terms or aggregate evidence-quality signals
                weights[key] += share
                via[key].add(c["feature"])
                meta[key] = {"field": field.split(".", 1)[-1], "provider": "lender" if field.startswith("@app")
                             else "glassbox", "source": field.split(".", 1)[0][1:], "value": None}
                continue
            rf = ev.resolved.get(field)
            if rf is None:
                key = f"MISSING:{field}"
                weights[key] += share
                via[key].add(c["feature"])
                meta[key] = {"field": field, "provider": None, "source": "missing", "value": None}
                continue
            facts = [ev.fact(fid) for fid in rf.supporting_fact_ids]
            total = sum(f.effective_reliability for f in facts) or 1.0
            for f in facts:
                w = share * f.effective_reliability / total
                weights[f.fact_id] += w
                via[f.fact_id].add(c["feature"])
                meta[f.fact_id] = {"field": f.field, "provider": f.provenance.provider,
                                   "source": f.provenance.source, "value": f.value}

    rows = [{"fact_id": k, **meta[k], "weight": round(w, 4), "via_features": sorted(via[k])}
            for k, w in weights.items()]
    rows.sort(key=lambda r: abs(r["weight"]), reverse=True)
    return rows
