import networkx as nx

from glassbox.decision.engine import DecisionEngine
from glassbox.graph.builder import build_graph, digest, influence_paths, to_json
from glassbox.graph.render import render_html
from tests.helpers import clean_records, make_app, rec

APP = make_app(amount=400000, new_emi=13500)


def conflicted_trace(engine):
    recs = clean_records(
        income=55000, emi=0, form={"declared_monthly_income": 110000},
        income_proof=rec("APPT0001", "income_proof", "salary_slip_upload",
                         {"verified_monthly_income": 110000, "document_type": "SALARY_SLIP"}),
        employer_verification=rec("APPT0001", "employer_verification", "hr_verify_api", {"reason": "NO_RESPONSE"},
                                  status="NOT_AVAILABLE"))
    return engine.decide(APP, recs)


def test_graph_has_all_node_types_and_is_acyclic(risk_model):
    t = conflicted_trace(DecisionEngine(risk_model))
    g = build_graph(t)
    types = {d["type"] for _, d in g.nodes(data=True)}
    assert {"Source", "Fact", "Field", "Feature", "Model", "Conflict", "MissingGap", "PolicyRule",
            "Decision"} <= types
    assert nx.is_directed_acyclic_graph(g)
    # every fact is traceable to a source
    for n, d in g.nodes(data=True):
        if d["type"] == "Fact":
            assert any(g.nodes[s]["type"] == "Source" for s in g.successors(n))
    # the decision is reachable from evidence
    assert nx.has_path(g, "fact:APPT0001:aa_gateway_1:avg_monthly_inflow", "decision")
    assert nx.has_path(g, "fact:APPT0001:salary_slip_upload:verified_monthly_income", "decision")


def test_contradicting_evidence_is_explicit(risk_model):
    g = build_graph(conflicted_trace(DecisionEngine(risk_model)))
    types = {d["type"] for _, _, d in g.edges(data=True)}
    assert {"EXTRACTED_FROM", "SUPPORTS", "INVOLVED_IN", "CONTRADICTS", "MISSING_FOR", "CONSTRAINS",
            "SCORES", "DERIVES"} <= types
    assert any(d["type"] == "Conflict" and d["severity"] in ("HIGH", "CRITICAL") for _, d in g.nodes(data=True))


def test_trace_carries_graph_digest_and_graph_is_deterministic(risk_model):
    t = conflicted_trace(DecisionEngine(risk_model))
    assert t.evidence_graph["sha256"] == digest(build_graph(t))["sha256"]
    assert t.evidence_graph["nodes"] > 20


def test_outcome_and_blame_are_attached_without_cycles(risk_model):
    t = conflicted_trace(DecisionEngine(risk_model))
    g = build_graph(t, {"label": "WENT_BAD", "bad_6m": True},
                    {"blame": [{"node": "src:salary_slip_upload", "share": 0.7}]})
    assert g.nodes["src:salary_slip_upload"]["blamed"]
    assert g.edges["src:salary_slip_upload", "outcome"]["type"] == "BLAMED_FOR"
    assert nx.is_directed_acyclic_graph(g)


def test_influence_paths_and_exports(risk_model, tmp_path):
    t = DecisionEngine(risk_model).decide(APP, clean_records())
    g = build_graph(t)
    paths = influence_paths(g)
    assert paths and paths[0]["path"][-1] == "decision"
    assert abs(paths[0]["contribution"]) >= abs(paths[-1]["contribution"])
    data = to_json(g)
    assert len(data["nodes"]) == g.number_of_nodes()
    html = render_html(g, tmp_path / "g.html")
    assert "vis-network" in html or "vis.js" in html or "vis-network.min.js" in html
