import pytest

from glassbox.evidence.builder import build_evidence
from glassbox.evidence.registry import SourceTrustRegistry
from glassbox.model.features import build_features
from glassbox.policy.engine import (Effect, PolicyContext, PolicyEngine, RuleResult, strongest_effect)
from tests.helpers import clean_records, make_app, rec


def conservative_overrides(ev):
    return {f: rf.conservative_value for f, rf in ev.resolved.items() if rf.conservative_value is not None}


def evaluate(app, recs, waivers=None):
    ev = build_evidence(app, recs, SourceTrustRegistry())
    ctx = PolicyContext(app, ev, build_features(app, ev),
                        build_features(app, ev, conservative_overrides(ev)))
    evals = PolicyEngine().evaluate(ctx, waivers)
    return {e.rule_id: e for e in evals}, strongest_effect(evals)


def test_pack_loads_and_is_versioned():
    eng = PolicyEngine()
    assert eng.version.startswith("policy-2024.06-r1-")
    assert len(eng.rules) >= 10


def test_clean_application_passes_everything():
    evals, effect = evaluate(make_app(), clean_records())
    assert effect == Effect.NONE
    assert all(e.result in (RuleResult.PASS, RuleResult.NOT_APPLICABLE) for e in evals.values())


def test_low_bureau_score_rejects():
    recs = clean_records(credit_bureau=rec("APPT0001", "credit_bureau", "bureau_alpha",
                                           {"bureau_score": 590, "dpd_events_12m": 0, "reported_existing_emi": 10000,
                                            "enquiries_6m": 1, "active_loans": 1}))
    evals, effect = evaluate(make_app(), recs)
    assert evals["P002_MIN_BUREAU_SCORE"].result == RuleResult.FAIL
    assert effect == Effect.REJECT


def test_thin_file_becomes_a_condition_not_a_rejection():
    recs = clean_records(credit_bureau=rec("APPT0001", "credit_bureau", "bureau_beta",
                                           {"reason": "NO_HIT_THIN_FILE"}, status="NOT_AVAILABLE"))
    evals, effect = evaluate(make_app(), recs)
    assert evals["P002_MIN_BUREAU_SCORE"].result == RuleResult.NOT_EVALUABLE
    assert evals["P002_MIN_BUREAU_SCORE"].effect == Effect.CONDITION
    assert "New-to-credit" in evals["P002_MIN_BUREAU_SCORE"].condition_text


def test_failed_kyc_rejects_and_missing_kyc_blocks():
    recs = clean_records(kyc=rec("APPT0001", "kyc", "video_kyc", {"identity_verified": False, "name_match_score": 0.4}))
    assert evaluate(make_app(), recs)[1] == Effect.REJECT
    recs = clean_records(kyc=rec("APPT0001", "kyc", "ekyc_service", {"reason": "SERVICE_TIMEOUT"}, status="NOT_AVAILABLE"))
    evals, effect = evaluate(make_app(), recs)
    assert evals["P010_KYC_VERIFIED"].result == RuleResult.NOT_EVALUABLE
    assert effect == Effect.INSUFFICIENT_EVIDENCE


def test_foir_is_fragile_when_only_optimistic_income_passes():
    # resolved income (verified sources) 60k is fine; but the bank statement says 34k
    app = make_app(new_emi=16850)
    recs = clean_records(
        income=60000, emi=4000,
        bank_statement=rec("APPT0001", "bank_statement", "aa_gateway_1",
                           {"avg_monthly_inflow": 34000, "emi_debits_monthly": 4000, "bounce_count_6m": 0,
                            "months_covered": 6}))
    evals, effect = evaluate(app, recs)
    foir = evals["P004_MAX_FOIR"]
    assert foir.result == RuleResult.PASS and foir.fragile
    assert foir.conservative_observed > 0.60
    assert effect.precedence >= Effect.ESCALATE.precedence


def test_ltv_tier_and_missing_valuation():
    app = make_app(product="HOME", amount=2_800_000, tenure=240, rate=9.0, new_emi=25000)
    recs = clean_records(form={"declared_property_value": 3_000_000},
                         property_valuation=rec("APPT0001", "property_valuation", "valuer_north",
                                                {"valuation_amount": 3_000_000}))
    evals, _ = evaluate(app, recs)
    assert evals["P005_MAX_LTV"].result == RuleResult.FAIL      # 93% > 90% tier cap
    recs = clean_records(property_valuation=rec("APPT0001", "property_valuation", "valuer_north",
                                                {"reason": "SITE_VISIT_PENDING"}, status="NOT_AVAILABLE"))
    evals, effect = evaluate(app, recs)
    assert evals["P012_VALUATION_PRESENT"].result == RuleResult.FAIL
    assert effect == Effect.INSUFFICIENT_EVIDENCE


def test_unresolved_severe_conflict_forces_escalation():
    recs = clean_records(
        income=55000, form={"declared_monthly_income": 110000},
        income_proof=rec("APPT0001", "income_proof", "salary_slip_upload",
                         {"verified_monthly_income": 110000, "document_type": "SALARY_SLIP"}))
    evals, effect = evaluate(make_app(), recs)
    assert evals["P020_NO_UNRESOLVED_SEVERE_CONFLICT"].result == RuleResult.FAIL
    assert effect.precedence >= Effect.ESCALATE.precedence


def test_high_value_needs_signoff_and_waiver_is_recorded():
    app = make_app(amount=6_000_000)
    evals, effect = evaluate(app, clean_records(income=400000))
    assert evals["P030_HIGH_VALUE_SIGNOFF"].effect == Effect.ESCALATE
    evals, effect = evaluate(app, clean_records(income=400000), waivers={"P030_HIGH_VALUE_SIGNOFF"})
    assert evals["P030_HIGH_VALUE_SIGNOFF"].result == RuleResult.WAIVED


def test_fair_lending_guard():
    evals, _ = evaluate(make_app(), clean_records())
    assert evals["P040_NO_PROTECTED_ATTRIBUTES"].result == RuleResult.PASS


def test_unknown_check_is_rejected():
    with pytest.raises(ValueError):
        PolicyEngine({"version": "x", "rules": [{"id": "X", "category": "c", "description": "d",
                                                 "check": "does_not_exist", "effect_on_fail": "REJECT",
                                                 "on_missing": "REJECT"}]})
