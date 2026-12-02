"""HTTP API and grounded narrator, end to end on the small test world."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from glassbox.api.main import create_app
from glassbox.api.service import GlassBoxService
from glassbox.narrator.guard import check
from glassbox.narrator.narrator import narrate, template_narrative
from glassbox.trace.schema import Verdict


@pytest.fixture(scope="module")
def client(small_world, risk_model):
    apps, grouped, truth = small_world
    svc = GlassBoxService(risk_model, apps, grouped, truth)
    return TestClient(create_app(svc)), svc


def _live_ids(svc, n):
    return [a["application_id"] for a in svc.list_applications(limit=n)]


def test_decision_roundtrip_with_narrative(client):
    c, svc = client
    app_id = _live_ids(svc, 1)[0]
    r = c.post("/decisions", json={"application_id": app_id})
    assert r.status_code == 200
    body = r.json()
    assert body["verdict"] in {v.value for v in Verdict}
    assert body["narrative"]["grounding"]["grounded"]
    assert body["verdict"] in body["narrative"]["text"]
    got = c.get(f"/decisions/{body['trace_id']}").json()
    assert got["trace_id"] == body["trace_id"] and got["schema_version"] == "glassbox.trace/v1"
    assert any(row["trace_id"] == body["trace_id"] for row in c.get("/decisions").json())
    again = c.post("/decisions", json={"application_id": app_id, "narrate": False}).json()
    assert again["trace_id"] == body["trace_id"] and not again["newly_recorded"]   # reproducible, no duplicate


def test_unknown_ids_are_404(client):
    c, _ = client
    assert c.post("/decisions", json={"application_id": "NOPE"}).status_code == 404
    assert c.get("/decisions/NOPE").status_code == 404
    assert c.post("/decisions", json={}).status_code == 422


def test_graph_json_and_html(client):
    c, svc = client
    tid = c.post("/decisions", json={"application_id": _live_ids(svc, 2)[1], "narrate": False}).json()["trace_id"]
    g = c.get(f"/decisions/{tid}/graph").json()
    types = {n["type"] for n in g["graph"]["nodes"]}
    assert {"Decision", "Source", "Fact", "PolicyRule"} <= types
    html = c.get(f"/decisions/{tid}/graph", params={"format": "html"})
    assert html.status_code == 200 and "<html" in html.text.lower()


def test_what_if_is_hypothetical_and_not_logged(client):
    c, svc = client
    tid = c.post("/decisions", json={"application_id": _live_ids(svc, 3)[2], "narrate": False}).json()["trace_id"]
    before = svc.ledger.count()
    r = c.post(f"/decisions/{tid}/what-if", json={"config": {"min_auto_confidence": 0.0}}).json()
    assert r["hypothetical"] and "verdict" in r["what_if"]
    assert svc.ledger.count() == before
    tight = c.post(f"/decisions/{tid}/what-if", json={"overrides": {"bureau_score": 450}}).json()
    assert tight["what_if"]["verdict"] in ("REJECT", "ESCALATE_TO_HUMAN", "INSUFFICIENT_EVIDENCE")
    assert c.post(f"/decisions/{tid}/what-if", json={"config": {"version": 1}}).status_code == 422


def test_outcomes_learning_and_audit(client):
    c, svc = client
    tids = [c.post("/decisions", json={"application_id": a, "narrate": False}).json()["trace_id"]
            for a in _live_ids(svc, 40)[5:40]]
    for tid in tids:
        r = c.post("/outcomes", json={"trace_id": tid})
        assert r.status_code == 200 and "outcome_class" in r.json()["comparison"]
    assert c.post("/outcomes", json={"trace_id": tids[0]}).status_code == 422      # append-only
    upd = c.post("/learning/update", json={"as_of": "2025-12-31"}).json()
    assert upd["update_id"].startswith("U")
    m = c.get("/learning/metrics").json()["live"]
    assert m["outcomes_received"] == len(tids) and m["learning_updates"] == 1
    v = c.get("/audit/verify").json()
    assert v["valid"] and v["entries"] == svc.ledger.count()
    entries = c.get("/audit/entries", params={"entry_type": "learning"}).json()
    assert entries[-1]["entry_type"] == "LEARNING"
    # the narrative of a decided-and-observed trace mentions its outcome
    assert "Outcome so far" in c.get(f"/decisions/{tids[1]}/narrative").json()["text"]


def test_tampering_is_detected_through_the_api(client):
    c, svc = client
    svc.ledger.conn.execute("UPDATE ledger SET payload = json_set(payload, '$.decision.decision_confidence', 0.999) "
                            "WHERE seq = (SELECT MIN(seq) FROM ledger)")
    v = c.get("/audit/verify").json()
    assert v["valid"] is False and v["reason"] == "payload was modified"


def test_guard_rejects_invented_facts(small_world, risk_model):
    apps, grouped, truth = small_world
    svc = GlassBoxService(risk_model, apps, grouped, truth)
    tr = svc.decide(_live_ids(svc, 1)[0])
    assert check(template_narrative(tr), tr).grounded
    other = next(v.value for v in Verdict if v not in (tr.decision.verdict, tr.decision.automated_verdict))
    fake = f"Decision: {tr.decision.verdict.value}. Risk is 97.3%. Approval is guaranteed. {other}. P099 failed."
    issues = " | ".join(check(fake, tr).issues)
    assert "97.3" in issues and "guarantee" in issues and other in issues and "P099" in issues
    assert not check("The application looks fine.", tr).grounded       # verdict must be stated


def test_llm_rewrite_falls_back_to_template_when_ungrounded(small_world, risk_model, monkeypatch):
    apps, grouped, truth = small_world
    svc = GlassBoxService(risk_model, apps, grouped, truth)
    tr = svc.decide(_live_ids(svc, 1)[0])
    import glassbox.narrator.narrator as nar
    monkeypatch.setattr(nar, "_llm_rewrite", lambda text: "Great news, approval guaranteed at 0.1% risk!")
    out = narrate(tr, use_llm=True)
    assert out["method"] == "template" and out["llm"]["status"] == "rejected_by_guard"
    good = f"In short: {tr.decision.verdict.value}."
    monkeypatch.setattr(nar, "_llm_rewrite", lambda text: good)
    out = narrate(tr, use_llm=True)
    assert out["method"].startswith("llm:") and out["text"] == good
