"""Evidence graph: a typed DAG of how a decision was reached.

Node types: Source, Fact, Field, Feature, Model, Conflict, MissingGap,
PolicyRule, Decision, Outcome.
Edge types: EXTRACTED_FROM, SUPPORTS, CONTRADICTS, INVOLVED_IN, MISSING_FOR,
DERIVES, SCORES, EVALUATES, CONSTRAINS, PENALISES, INFORMS, OBSERVED_AS, BLAMED_FOR.

The graph is derived deterministically from a DecisionTrace (plus, later, its
outcome and error attribution), so the trace only needs to carry a digest.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import networkx as nx

from glassbox.model.features import FEATURE_LINEAGE
from glassbox.policy.engine import Effect, RuleResult
from glassbox.trace.schema import DecisionTrace

DECISION = "decision"
MODEL = "model:risk"


def _short(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:,.2f}" if abs(v) < 1000 else f"{v:,.0f}"
    return str(v)


def build_graph(trace: DecisionTrace, outcome: dict[str, Any] | None = None,
                attribution: dict[str, Any] | None = None) -> nx.DiGraph:
    g = nx.DiGraph(trace_id=trace.trace_id, application_id=trace.application_id)
    d = trace.decision
    g.add_node(DECISION, type="Decision", label=f"{d.verdict.value}\n{d.decision_confidence:.0%} confident",
               verdict=d.verdict.value, automated_verdict=d.automated_verdict.value,
               confidence=d.decision_confidence)
    u = trace.uncertainty
    g.add_node(MODEL, type="Model", label=f"risk model\nP(bad)={u.risk:.1%}", risk=u.risk,
               version=trace.versions.model)
    g.add_edge(MODEL, DECISION, type="INFORMS", weight=u.risk)

    # Sources and facts
    for e in trace.evidence_used:
        src = f"src:{e.provider or e.source}"
        if src not in g:
            g.add_node(src, type="Source", label=e.provider or e.source, source=e.source,
                       reliability=e.source_reliability)
        fid = f"fact:{e.fact_id}"
        g.add_node(fid, type="Fact", label=f"{e.field}={_short(e.value)}", field=e.field, value=e.value,
                   provider=e.provider, role=e.resolution_role, weight=e.model_weight,
                   stale=e.is_stale, self_declared=e.self_declared, reliability=e.effective_reliability)
        g.add_edge(fid, src, type="EXTRACTED_FROM", observed_at=e.observed_at, freshness_days=e.freshness_days)

    # Resolved fields
    for rf in trace.resolved_fields:
        fld = f"field:{rf.field}"
        g.add_node(fld, type="Field", label=f"{rf.field}\n{_short(rf.value)}", value=rf.value,
                   status=rf.status.value, belief=rf.belief_confidence)
        for fid in rf.supporting_fact_ids:
            g.add_edge(f"fact:{fid}", fld, type="SUPPORTS")
        for fid in rf.rejected_fact_ids:
            g.add_edge(f"fact:{fid}", fld, type="CONTRADICTS")

    # Features -> model
    contrib = {c["feature"]: c for c in trace.model_explanation}
    for feat, c in contrib.items():
        fn = f"feature:{feat}"
        g.add_node(fn, type="Feature", label=f"{feat}\n{c['contribution']:+.2f}", value=c["value"],
                   contribution=c["contribution"])
        g.add_edge(fn, MODEL, type="SCORES", weight=c["contribution"])
        for field in FEATURE_LINEAGE.get(feat, []):
            if not field.startswith("@") and f"field:{field}" in g:
                g.add_edge(f"field:{field}", fn, type="DERIVES")

    # Conflicts
    for c in trace.conflicts:
        cn = f"conflict:{c.code}"
        g.add_node(cn, type="Conflict", label=c.code, severity=c.severity.value, status=c.status.value,
                   decision_critical=c.decision_critical, rationale=c.rationale)
        for cl in c.claims:
            if f"fact:{cl.fact_id}" in g:
                g.add_edge(f"fact:{cl.fact_id}", cn, type="INVOLVED_IN")
        if c.field and f"field:{c.field}" in g:
            g.add_edge(cn, f"field:{c.field}", type="CONTRADICTS")
        penalty = u.penalties.get(f"conflict:{c.code}")
        if penalty is not None:
            g.add_edge(cn, DECISION, type="PENALISES", weight=penalty)

    # Missing information
    for m in trace.missing_information:
        mn = f"missing:{m.source}:{m.required_by}"
        g.add_node(mn, type="MissingGap", label=f"missing {m.source}" if m.required_by != "REQ_FRESHNESS"
                   else f"stale {m.source}", severity=m.severity.value, reason=m.reason,
                   could_flip=m.could_flip_decision, action=m.request_action)
        target = f"field:{m.field}" if m.field and f"field:{m.field}" in g else DECISION
        g.add_edge(mn, target, type="MISSING_FOR")
        if target != DECISION:
            g.add_edge(mn, DECISION, type="PENALISES")

    # Policy rules
    for p in trace.policy_evaluations:
        if p.result == RuleResult.NOT_APPLICABLE:
            continue
        pn = f"rule:{p.rule_id}"
        g.add_node(pn, type="PolicyRule", label=p.rule_id, result=p.result.value, effect=p.effect.value,
                   fragile=p.fragile, reason=p.reason)
        for field in p.evidence_fields:
            if f"field:{field}" in g:
                g.add_edge(f"field:{field}", pn, type="EVALUATES")
        g.add_edge(pn, DECISION, type="CONSTRAINS", binding=p.effect != Effect.NONE)

    # Outcome & blame
    if outcome is not None:
        attrs = {k: v for k, v in outcome.items()
                 if k not in ("type", "label") and (isinstance(v, (str, int, float, bool)) or v is None)}
        g.add_node("outcome", type="Outcome", label=outcome.get("label", "outcome"), **attrs)
        g.add_edge(DECISION, "outcome", type="OBSERVED_AS")
    if attribution:
        for blame in attribution.get("blame", []):
            node = blame.get("node")
            if node and node in g:
                g.nodes[node]["blamed"] = True
                g.nodes[node]["blame_share"] = blame["share"]
                if "outcome" in g:
                    g.add_edge(node, "outcome", type="BLAMED_FOR", share=blame["share"])
    return g


def to_json(g: nx.DiGraph) -> dict[str, Any]:
    data = nx.node_link_data(g, edges="edges")
    return json.loads(json.dumps(data, default=str))


def digest(g: nx.DiGraph) -> dict[str, Any]:
    payload = json.dumps(to_json(g), sort_keys=True).encode()
    types: dict[str, int] = {}
    for _, t in g.nodes(data="type"):
        types[t] = types.get(t, 0) + 1
    return {"nodes": g.number_of_nodes(), "edges": g.number_of_edges(), "node_types": types,
            "sha256": hashlib.sha256(payload).hexdigest()}


def influence_paths(g: nx.DiGraph, top_k: int = 5) -> list[dict[str, Any]]:
    """Strongest Source -> Fact -> Field -> Feature -> Model chains, by |SHAP| of the feature."""
    paths = []
    for fn, data in g.nodes(data=True):
        if data.get("type") != "Feature":
            continue
        for fld in g.predecessors(fn):
            if g.nodes[fld].get("type") != "Field":
                continue
            for fact in g.predecessors(fld):
                if g.edges[fact, fld]["type"] != "SUPPORTS":
                    continue
                src = next((s for s in g.successors(fact) if g.nodes[s]["type"] == "Source"), None)
                paths.append({"path": [src, fact, fld, fn, MODEL, DECISION],
                              "contribution": data["contribution"],
                              "provider": g.nodes[src]["label"] if src else None,
                              "fact": g.nodes[fact]["label"], "feature": fn.split(":", 1)[1]})
    paths.sort(key=lambda p: abs(p["contribution"]), reverse=True)
    seen, out = set(), []
    for p in paths:
        key = (p["provider"], p["feature"])
        if key not in seen:
            seen.add(key)
            out.append(p)
        if len(out) == top_k:
            break
    return out
