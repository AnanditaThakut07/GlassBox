import json

import pytest

from glassbox.decision.engine import DecisionEngine
from glassbox.trace.schema import DecisionTrace, Verdict
from glassbox.trace.store import AuditLedger
from tests.helpers import clean_records, make_app, rec

APP = make_app(amount=400000, new_emi=13500)


@pytest.fixture
def engine(risk_model):
    return DecisionEngine(risk_model)


def test_clean_application_is_approved_with_full_trace(engine):
    t = engine.decide(APP, clean_records(income=90000, emi=5000))
    assert t.decision.verdict == Verdict.APPROVE
    assert t.decision.decision_confidence > 0.8
    assert [s.name for s in t.reasoning_path] == ["INGEST", "RESOLVE", "DETECT_GAPS", "SCORE", "EXPLAIN",
                                                  "POLICY", "SYNTHESIZE", "VALUE_OF_INFORMATION", "SELF_AUDIT_GATE"]
    assert t.evidence_used and all(e.record_id and e.source for e in t.evidence_used)
    assert any(e.model_weight != 0 for e in t.evidence_used)
    assert t.policy_evaluations and t.versions.model == engine.model.version
    assert t.uncertainty.risk_low <= t.uncertainty.risk <= t.uncertainty.risk_high


def test_trace_is_machine_readable_and_roundtrips(engine):
    t = engine.decide(APP, clean_records())
    payload = json.loads(t.model_dump_json())
    assert payload["schema_version"] == "glassbox.trace/v1"
    assert DecisionTrace.model_validate(payload) == t


def test_decisions_are_deterministic(engine):
    a = engine.decide(APP, clean_records())
    b = engine.decide(APP, clean_records())
    assert a.trace_id == b.trace_id
    assert a.model_dump_json() == b.model_dump_json()


def test_failed_kyc_can_never_be_approved(engine):
    recs = clean_records(income=150000, emi=0,
                         kyc=rec("APPT0001", "kyc", "video_kyc", {"identity_verified": False, "name_match_score": 0.41}))
    t = engine.decide(APP, recs)
    assert t.decision.verdict == Verdict.REJECT
    assert any("could NOT verify identity" in r for r in t.decision.rationale)


def test_forged_income_document_is_escalated_not_approved(engine):
    recs = clean_records(
        income=55000, emi=0, form={"declared_monthly_income": 110000},
        income_proof=rec("APPT0001", "income_proof", "salary_slip_upload",
                         {"verified_monthly_income": 110000, "document_type": "SALARY_SLIP"}))
    t = engine.decide(APP, recs)
    assert not t.decision.verdict.extends_credit
    codes = {c.code for c in t.conflicts}
    assert "INV04_DOCUMENT_MIRRORS_DECLARATION" in codes
    assert t.uncertainty.structural_confidence < engine.decide(APP, clean_records()).uncertainty.structural_confidence


def test_missing_income_evidence_gives_insufficient_evidence_with_actions(engine):
    recs = clean_records(
        bank_statement=rec("APPT0001", "bank_statement", "aa_gateway_1", {"reason": "CONSENT_NOT_GRANTED"},
                           status="NOT_AVAILABLE"),
        income_proof=rec("APPT0001", "income_proof", "salary_slip_upload", {"reason": "DOCUMENT_NOT_SUBMITTED"},
                         status="NOT_AVAILABLE"))
    t = engine.decide(APP, recs)
    assert t.decision.verdict == Verdict.INSUFFICIENT_EVIDENCE
    assert any("account-aggregator" in a for a in t.decision.required_actions)


def test_value_of_information_is_computed_for_gaps(engine):
    recs = clean_records(income=45000, emi=9000,
                         credit_bureau=rec("APPT0001", "credit_bureau", "bureau_beta",
                                           {"reason": "NO_HIT_THIN_FILE"}, status="NOT_AVAILABLE"))
    t = engine.decide(make_app(amount=700000, new_emi=23500), recs)
    gap = next(m for m in t.missing_information if m.source == "credit_bureau")
    assert gap.could_flip_decision is not None and gap.flip_detail


def test_policy_failure_beats_low_risk(engine):
    recs = clean_records(income=200000, emi=0,
                         credit_bureau=rec("APPT0001", "credit_bureau", "bureau_alpha",
                                           {"bureau_score": 600, "dpd_events_12m": 0, "reported_existing_emi": 0,
                                            "enquiries_6m": 0, "active_loans": 0}))
    t = engine.decide(APP, recs)
    assert t.decision.verdict == Verdict.REJECT
    assert t.decision.automated_verdict == Verdict.REJECT


def test_ledger_chain_detects_tampering(engine, tmp_path):
    led = AuditLedger(tmp_path / "ledger.db")
    traces = [engine.decide(make_app(app_id=f"APPT{i:04d}"), clean_records(app_id=f"APPT{i:04d}", income=60000 + i * 5000))
              for i in range(5)]
    for t in traces:
        led.record_trace(t)
    led.record_outcome(traces[0].trace_id, {"bad_6m": False}, traces[0].application_id)
    assert led.verify_chain()["valid"]
    assert led.get_trace(traces[0].trace_id).post_decision_outcome == {"bad_6m": False}
    assert led.count("TRACE") == 5 and led.list_traces()[0]["trace_id"] == traces[-1].trace_id

    # an insider quietly flips a past verdict
    led.conn.execute("UPDATE ledger SET payload = replace(payload, '\"APPROVE\"', '\"REJECT\"') WHERE seq = 2")
    led.conn.commit()
    check = led.verify_chain()
    assert not check["valid"] and check["broken_at_seq"] == 2
