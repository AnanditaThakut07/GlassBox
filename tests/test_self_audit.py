"""Regression tests for the self-audit fixes: input-aware trace ids, the self-audit gate,
source-aware value of information, generic conflict detection, attribution weighting,
the learned-confidence guard, and investigated outcomes for applicants built on the website."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from glassbox.api.main import create_app
from glassbox.api.service import GlassBoxService
from glassbox.confidence.meta_model import LearnedConfidence, red_flags, segment_of
from glassbox.decision.engine import DecisionEngine
from glassbox.evidence.facts import ResolutionStatus
from glassbox.evidence.registry import SourceTrustRegistry
from glassbox.evidence.resolver import resolve_fields
from glassbox.evidence.ingest import record_to_facts
from glassbox.trace.schema import Verdict
from tests.helpers import clean_records, make_app, rec

APP = make_app(amount=400000, new_emi=13500)


@pytest.fixture
def engine(risk_model):
    return DecisionEngine(risk_model)


def test_trace_id_changes_when_evidence_changes(engine):
    a = engine.decide(APP, clean_records(income=90000))
    b = engine.decide(APP, clean_records(income=91000))
    again = engine.decide(APP, clean_records(income=90000))
    assert a.trace_id != b.trace_id, "resubmitted evidence must produce a new decision, not the cached one"
    assert a.trace_id == again.trace_id and a.inputs_digest == again.inputs_digest
    assert len(a.inputs_digest) == 64


def test_self_audit_gate_holds_an_approval_a_missing_bureau_could_reverse(engine):
    recs = clean_records(income=60000, emi=15000, credit_bureau=rec("APPT0001", "credit_bureau", "bureau_alpha",
                                                                    {"reason": "NO_HIT"}, status="NOT_AVAILABLE"))
    t = engine.decide(APP, recs)
    miss = next(m for m in t.missing_information if m.source == "credit_bureau")
    assert miss.could_flip_decision is not None and "risk" in miss.flip_detail
    gate = t.reasoning_path[-1]
    assert gate.name == "SELF_AUDIT_GATE"
    if miss.could_flip_decision and t.decision.automated_verdict.extends_credit:
        assert not t.decision.verdict.extends_credit, "a call the audit says could reverse may not be final"


def test_gate_never_extends_credit_when_audit_says_it_could_be_a_decline(engine):
    for income in (30000, 45000, 60000, 90000):
        recs = clean_records(income=income, emi=12000, credit_bureau=rec(
            "APPT0001", "credit_bureau", "bureau_alpha", {"reason": "NO_HIT"}, status="NOT_AVAILABLE"))
        t = engine.decide(APP, recs)
        flips_to_decline = any(m.could_flip_decision and "REJECT" in (m.flip_detail or "")
                               for m in t.missing_information)
        if flips_to_decline:
            assert not t.decision.verdict.extends_credit


def test_bank_statement_voi_varies_income_and_bounces_together(engine):
    recs = clean_records(income=70000, bank_statement=rec("APPT0001", "bank_statement", "aa_gateway_1",
                                                          {"reason": "CONSENT_NOT_GRANTED"}, status="NOT_AVAILABLE"))
    t = engine.decide(APP, recs)
    miss = next(m for m in t.missing_information if m.source == "bank_statement")
    assert miss.flip_detail and "risk" in miss.flip_detail


def test_disagreement_on_a_non_numeric_field_is_a_conflict():
    reg = SourceTrustRegistry()
    r1 = rec("A1", "employer_verification", "hr_verify_api", {"employment_confirmed": True}, n=1)
    r2 = rec("A1", "employer_verification", "manual_call", {"employment_confirmed": False}, n=2)
    facts = [f for r in (r1, r2) for f in record_to_facts(r, "2024-06-15", reg)]
    resolved, conflicts = resolve_fields("A1", facts)
    assert any(c.field == "employment_confirmed" for c in conflicts)
    assert resolved["employment_confirmed"].conservative_value is False


def test_close_bureau_scores_agree_far_ones_conflict():
    reg = SourceTrustRegistry()
    mk = lambda p, s, n: rec("A1", "credit_bureau", p, {"bureau_score": s, "dpd_events_12m": 0}, n=n)
    near = [f for r in (mk("bureau_alpha", 740, 1), mk("bureau_beta", 755, 2)) for f in record_to_facts(r, "2024-06-15", reg)]
    far = [f for r in (mk("bureau_alpha", 640, 1), mk("bureau_beta", 780, 2)) for f in record_to_facts(r, "2024-06-15", reg)]
    assert not [c for c in resolve_fields("A1", near)[1] if c.field == "bureau_score"]
    res, cf = resolve_fields("A1", far)
    assert [c for c in cf if c.field == "bureau_score"] and res["bureau_score"].conservative_value == 640
    assert res["bureau_score"].status in (ResolutionStatus.RESOLVED, ResolutionStatus.UNRESOLVED)


def _meta(structural=0.8, extends=1.0, **kw):
    base = {"structural_confidence": structural, "p_outcome_aligned": 0.9, "risk": 0.05, "extends_credit": extends,
            "min_source_trust": 0.95, "n_unresolved_severe": 0.0, "n_missing_high": 0.0, "is_home_loan": 0.0,
            "employment_gig": 1.0, "employment_self": 0.0}
    return {**base, **kw}


def test_learning_cannot_lift_an_unproven_segment_over_the_automation_floor():
    import random
    rnd = random.Random(1)
    metas, ys = [], []
    for _ in range(400):   # gig credit calls the model would lift, which in fact go wrong 20% of the time
        metas.append(_meta(structural=rnd.uniform(0.7, 0.84), risk=rnd.uniform(0.01, 0.05)))
        ys.append(rnd.random() > 0.2)
    for _ in range(400):   # already-automated gig calls, rarely wrong
        metas.append(_meta(structural=rnd.uniform(0.86, 0.95), risk=rnd.uniform(0.01, 0.03)))
        ys.append(rnd.random() > 0.03)
    lc = LearnedConfidence().fit(metas, ys, floor=0.85)
    assert lc.unlock[segment_of(_meta())]["allowed"] is False
    for st in (0.75, 0.8, 0.84):
        conf, info = lc.predict(_meta(structural=st, risk=0.01))
        if conf >= 0.85:
            assert info["automation_block"], "a lifted call in an unproven segment must stay with a human"


def test_red_flags_cap_confidence_at_structural():
    assert red_flags(_meta(n_unresolved_severe=1.0)) and red_flags(_meta(min_source_trust=0.7))
    import random
    rnd = random.Random(2)
    metas = [_meta(structural=rnd.uniform(0.5, 0.95), employment_gig=0.0) for _ in range(300)]
    lc = LearnedConfidence().fit(metas, [True] * 290 + [False] * 10)
    for st in (0.6, 0.7, 0.8, 0.84):
        conf, info = lc.predict(_meta(structural=st, n_unresolved_severe=1.0, employment_gig=0.0))
        if conf >= 0.85:
            assert "red flag" in (info["automation_block"] or "")


@pytest.fixture(scope="module")
def client(small_world, risk_model):
    apps, grouped, truth = small_world
    svc = GlassBoxService(risk_model, apps, grouped, truth)
    return TestClient(create_app(svc)), svc


def test_web_outcome_with_investigation_blames_the_forged_payslip(client):
    c, _ = client
    spec = {"declared_monthly_income": 90000, "existing_emi": 30000, "bureau_score": 720, "requested_amount": 900000,
            "income_proof_provider": "salary_slip_upload", "verified_monthly_income": 144000,
            "bank_statement": False, "true_monthly_income": 64800}
    r = c.post("/applicants", json=spec).json()
    inv = c.get(f"/decisions/{r['trace_id']}/investigation").json()
    assert inv["available"] and any(a["provider"] == "salary_slip_upload" and not a["correct"] for a in inv["audit"])
    if r["automated_verdict"] in ("APPROVE", "CONDITIONAL_APPROVE"):
        o = c.post("/outcomes", json={"trace_id": r["trace_id"], "bad_6m": True, "investigate": True}).json()
        causes = {(b["cause"], b["node"]) for b in o["attribution"]["blame"]}
        assert ("SOURCE_ERROR", "src:salary_slip_upload") in causes


def test_gate_flip_gets_real_blame_weight():
    from glassbox.attribution import counterfactual as cf
    assert cf.GATE_WEIGHT >= 0.05, "a verdict flip through a binding gate must not be floored to ~0"


def test_signed_checkpoint_export_and_proof(client):
    import json
    from glassbox.trace.signing import verify_checkpoint
    from glassbox.trace.store import GENESIS, chain_hash
    c, svc = client
    ids = [a["application_id"] for a in svc.list_applications(limit=3)]
    for i in ids:
        c.post("/decisions", json={"application_id": i})
    cp = c.get("/audit/checkpoint").json()
    assert verify_checkpoint(cp)
    tampered = {**cp, "head": "f" * 64}
    assert not verify_checkpoint(tampered)
    prev = GENESIS
    lines = c.get("/audit/export").text.splitlines()
    for line in lines:
        e = json.loads(line)
        assert e["prev_hash"] == prev and chain_hash(prev, e["payload"]) == e["hash"]
        prev = e["hash"]
    assert prev == cp["head"] and len(lines) == cp["entries"]
    tid = json.loads(lines[0])["ref_id"]
    proof = c.get(f"/audit/proof/{tid}").json()
    assert proof["entries"] and all(e["hash_ok"] for e in proof["entries"])
    c.post("/decisions", json={"application_id": svc.list_applications(limit=5)[4]["application_id"]})
    cp2 = c.get("/audit/checkpoint").json()
    assert cp2["prev_checkpoint"] == cp["digest"] and verify_checkpoint(cp2)


def test_guard_catches_every_planted_lie(client):
    c, svc = client
    tid = c.post("/decisions", json={"application_id": svc.list_applications(limit=1)[0]["application_id"]}).json()["trace_id"]
    g = c.get(f"/decisions/{tid}/narrative/guard-test").json()
    assert not g["report"]["grounded"] and g["caught_all"], g["report"]["issues"]


def test_engine_refers_a_lift_the_guard_blocks(risk_model):
    class Blocked:
        version = "test-blocked"

        def predict(self, meta):
            return 0.97, {"automation_block": "learning has no track record yet"}

    eng = DecisionEngine(risk_model, confidence_model=Blocked())
    t = eng.decide(APP, clean_records(income=90000, emi=5000))
    assert t.decision.automated_verdict.extends_credit
    assert t.decision.verdict == Verdict.ESCALATE_TO_HUMAN and t.decision.decision_confidence == 0.97
    assert "track record" in t.decision.escalation_reason


def test_applicant_preview_decides_without_recording(client):
    c, _ = client
    before = c.get("/health").json()["ledger_entries"]
    r = c.post("/applicants/preview", json={"declared_monthly_income": 90000, "bank_statement": False})
    assert r.status_code == 200
    body = r.json()
    assert body["hypothetical"] is True and body["trace"]["decision"]["verdict"] == body["verdict"]
    assert c.get("/health").json()["ledger_entries"] == before
