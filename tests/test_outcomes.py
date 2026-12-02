import pandas as pd
import pytest

from glassbox.attribution.counterfactual import Attributor
from glassbox.decision.engine import DecisionEngine
from glassbox.outcomes.comparator import Outcome, OutcomeClass, compare
from glassbox.outcomes.investigation import audit_provider_claims, claim_is_correct, corrected_records
from glassbox.outcomes.simulator import OutcomeSimulator
from glassbox.trace.schema import Verdict
from tests.helpers import clean_records, make_app, rec

APP = make_app(amount=400000, new_emi=13500)
TRUE_SALARIED = {"monthly_income": 90000.0, "existing_emi": 5000.0, "bureau_score": 760, "dpd_events_12m": 0,
                 "employment_confirmed": True, "identity_verified": True, "bounce_count_6m": 0}


@pytest.fixture
def engine(risk_model):
    return DecisionEngine(risk_model)


def outcome(trace, bad, action="BOOKED", observation="BOOKED_LOAN", findings=None, by="ENGINE"):
    return Outcome(trace_id=trace.trace_id, application_id=trace.application_id, observed_at="2024-12-15",
                   observation=observation, final_decision_by=by, final_action=action, bad_6m=bad,
                   label="WENT_BAD" if bad else "REPAID", investigated=findings is not None, findings=findings)


def test_claim_checks_respect_tolerances():
    assert claim_is_correct("monthly_income", 100000, 92000, "SALARIED")
    assert not claim_is_correct("monthly_income", 150000, 90000, "SALARIED")
    assert claim_is_correct("monthly_income", 125000, 100000, "SELF_EMPLOYED")
    assert claim_is_correct("bureau_score", 760, 740)
    assert not claim_is_correct("employment_confirmed", True, False)


def test_comparator_classes(engine):
    t = engine.decide(APP, clean_records(income=90000, emi=5000))
    assert t.decision.verdict == Verdict.APPROVE
    assert compare(t, outcome(t, False)).outcome_class == OutcomeClass.CORRECT_APPROVE
    c = compare(t, outcome(t, True))
    assert c.outcome_class == OutcomeClass.FALSE_APPROVE and c.automated_correct is False
    assert c.overconfident == (t.decision.decision_confidence >= 0.8)
    assert c.risk_error == pytest.approx(1 - t.uncertainty.risk, abs=1e-3)
    assert compare(t, outcome(t, None)).outcome_class == OutcomeClass.UNOBSERVED


def test_escalation_classes(engine):
    recs = clean_records(income=55000, emi=0, form={"declared_monthly_income": 110000},
                         income_proof=rec("APPT0001", "income_proof", "salary_slip_upload",
                                          {"verified_monthly_income": 110000, "document_type": "SALARY_SLIP"}))
    t = engine.decide(APP, recs)
    assert t.decision.verdict == Verdict.ESCALATE_TO_HUMAN
    saved = compare(t, outcome(t, True, action="DECLINED", observation="SHADOW_BUREAU", by="HUMAN"))
    missed = compare(t, outcome(t, True, by="HUMAN"))
    if t.decision.automated_verdict.extends_credit:
        assert saved.outcome_class == OutcomeClass.ESCALATION_SAVED
    assert missed.outcome_class == OutcomeClass.HUMAN_MISS


def test_simulator_observability(engine, small_world):
    apps, grouped, truth = small_world
    sim = OutcomeSimulator(truth)
    seen = {"BOOKED_LOAN": 0, "SHADOW_BUREAU": 0, "NOT_TRACKABLE": 0, "WITHDRAWN": 0}
    for a in apps[apps["split"] == "live"].head(150).to_dict("records"):
        t = engine.decide(a, grouped[a["application_id"]])
        o = sim.observe(t)
        seen[o.observation] += 1
        if o.observation == "NOT_TRACKABLE":
            assert o.bad_6m is None
        if o.final_action == "BOOKED" and o.bad_6m:
            assert o.investigated and o.findings      # every default is reviewed
    assert seen["BOOKED_LOAN"] > 0 and seen["SHADOW_BUREAU"] + seen["NOT_TRACKABLE"] > 0


def test_audit_and_correction_of_provider_claims():
    recs = clean_records(income=90000, emi=5000, form={"declared_monthly_income": 150000})
    audit = audit_provider_claims(recs, TRUE_SALARIED, "SALARIED")
    wrong = {(a["provider"], a["field"]) for a in audit if not a["correct"]}
    assert wrong == {("application_form", "monthly_income")}
    fixed = corrected_records(recs, TRUE_SALARIED, providers={"application_form"}, as_of="2024-06-15")
    form = next(r for r in fixed if r["source"] == "application_form")
    assert form["payload"]["declared_monthly_income"] == 90000.0


def test_forged_document_is_blamed_for_false_approval(engine):
    # forged slip mirrors an inflated declaration; bank statement withheld -> engine approves
    recs = clean_records(
        income=110000, emi=0, form={"declared_monthly_income": 110000},
        income_proof=rec("APPT0001", "income_proof", "salary_slip_upload",
                         {"verified_monthly_income": 110000, "document_type": "SALARY_SLIP"}),
        bank_statement=rec("APPT0001", "bank_statement", "aa_gateway_1", {"reason": "CONSENT_NOT_GRANTED"},
                           status="NOT_AVAILABLE"))
    app = make_app(amount=900000, new_emi=30000)
    t = engine.decide(app, recs)
    assert t.decision.automated_verdict.extends_credit
    truth = {**TRUE_SALARIED, "monthly_income": 38000.0, "existing_emi": 0.0}
    o = outcome(t, True, findings=truth)
    res = Attributor(engine).attribute(app, recs, t, o, compare(t, o))
    nodes = {b["node"]: b for b in res["blame"]}
    assert "src:salary_slip_upload" in nodes or "missing:bank_statement:REQ_BANK_STATEMENT" in nodes
    assert sum(b["share"] for b in res["blame"]) == pytest.approx(1.0, abs=1e-3)
    assert all(b["cause"] in ("SOURCE_ERROR", "MISSING_EVIDENCE", "CONFLICT_MISRESOLVED", "THRESHOLD_GAP")
               for b in res["blame"])
    assert any(a["provider"] == "salary_slip_upload" and not a["correct"] for a in res["provider_audit"])


def test_policy_too_strict_is_blamed_for_false_rejection(engine):
    recs = clean_records(income=150000, emi=0,
                         credit_bureau=rec("APPT0001", "credit_bureau", "bureau_alpha",
                                           {"bureau_score": 640, "dpd_events_12m": 0, "reported_existing_emi": 0,
                                            "enquiries_6m": 0, "active_loans": 0}))
    t = engine.decide(APP, recs)
    assert t.decision.verdict == Verdict.REJECT
    o = outcome(t, False, action="DECLINED", observation="SHADOW_BUREAU")
    res = Attributor(engine).attribute(APP, recs, t, o, compare(t, o))
    assert res["blame"][0]["cause"] == "POLICY_TOO_STRICT"
    assert res["blame"][0]["node"] == "rule:P002_MIN_BUREAU_SCORE"


def test_accurate_evidence_bad_outcome_is_irreducible_or_miscalibration(engine):
    recs = clean_records(income=90000, emi=5000)
    t = engine.decide(APP, recs)
    o = outcome(t, True, findings=TRUE_SALARIED)
    cmp = compare(t, o)
    res = Attributor(engine).attribute(APP, recs, t, o, cmp)
    assert res["blame"][0]["cause"] in ("IRREDUCIBLE_RISK", "THRESHOLD_GAP")
    if res["blame"][0]["cause"] == "IRREDUCIBLE_RISK":
        stats = {"PERSONAL/SALARIED": {"n": 80, "observed_bad_rate": 0.20, "mean_predicted_risk": 0.05}}
        res2 = Attributor(engine).attribute(APP, recs, t, o, cmp, segment_stats=stats)
        assert res2["blame"][0]["cause"] == "MODEL_MISCALIBRATION"


def test_correct_decisions_are_not_attributed(engine):
    t = engine.decide(APP, clean_records(income=90000, emi=5000))
    o = outcome(t, False)
    assert Attributor(engine).attribute(APP, clean_records(income=90000, emi=5000), t, o, compare(t, o)) is None
