import pytest

from glassbox.evidence.builder import build_evidence
from glassbox.evidence.facts import ResolutionStatus, Severity
from glassbox.evidence.registry import SourceTrustRegistry
from tests.helpers import clean_records, make_app, rec

APP = make_app()


@pytest.fixture
def registry():
    return SourceTrustRegistry()


def codes(bundle):
    return {c.code for c in bundle.conflicts}


def test_clean_applicant_has_no_conflicts_or_gaps(registry):
    b = build_evidence(APP, clean_records(), registry)
    assert b.conflicts == []
    assert b.missing == []
    assert b.resolved["monthly_income"].status == ResolutionStatus.AGREED
    assert b.resolved["monthly_income"].value == pytest.approx(80800, rel=0.02)


def test_every_fact_has_provenance_and_trust(registry):
    b = build_evidence(APP, clean_records(), registry)
    assert b.facts
    for f in b.facts:
        assert f.provenance.record_id and f.provenance.source
        assert 0 < f.effective_reliability <= 1
        assert f.provenance.freshness_days is not None


def test_inflated_income_is_resolved_in_favour_of_verified_sources(registry):
    recs = clean_records(income=60000, form={"declared_monthly_income": 120000})
    b = build_evidence(APP, recs, registry)
    rf = b.resolved["monthly_income"]
    assert rf.status == ResolutionStatus.RESOLVED
    assert rf.value == pytest.approx(60600, rel=0.02)
    assert rf.conservative_value == 60000
    c = next(c for c in b.conflicts if c.code == "CNF_MONTHLY_INCOME")
    assert c.severity in (Severity.MEDIUM, Severity.HIGH)
    assert c.chosen_provider in ("payroll_api", "aa_gateway_1")
    assert any("application_form" in f for f in rf.rejected_fact_ids)


def test_forged_slip_mirroring_declaration_is_flagged(registry):
    recs = clean_records(
        income=55000, form={"declared_monthly_income": 110000},
        income_proof=rec("APPT0001", "income_proof", "salary_slip_upload",
                         {"verified_monthly_income": 110000, "document_type": "SALARY_SLIP"}))
    b = build_evidence(APP, recs, registry)
    assert "INV04_DOCUMENT_MIRRORS_DECLARATION" in codes(b)
    assert b.resolved["monthly_income"].status == ResolutionStatus.UNRESOLVED


def test_stale_bureau_with_new_borrowing_is_flagged(registry):
    recs = clean_records(
        emi=20000,
        credit_bureau=rec("APPT0001", "credit_bureau", "bureau_beta",
                          {"bureau_score": 790, "dpd_events_12m": 0, "reported_existing_emi": 5000,
                           "enquiries_6m": 1, "active_loans": 1}, observed_at="2024-01-05"))
    b = build_evidence(APP, recs, registry)
    assert "INV03_STALE_BUREAU_NEW_BORROWING" in codes(b)
    stale = [m for m in b.missing if m.required_by == "REQ_FRESHNESS"]
    assert stale and stale[0].source == "credit_bureau"
    bureau_fact = next(f for f in b.facts if f.provenance.source == "credit_bureau")
    assert bureau_fact.provenance.is_stale
    assert bureau_fact.effective_reliability < bureau_fact.source_reliability


def test_unconfirmed_employment_is_a_conflict(registry):
    recs = clean_records(employer_verification=rec("APPT0001", "employer_verification", "hr_verify_api",
                                                   {"employment_confirmed": False}))
    assert "INV01_EMPLOYMENT_NOT_CONFIRMED" in codes(build_evidence(APP, recs, registry))


def test_undisclosed_loans_are_flagged(registry):
    recs = clean_records(emi=15000, form={"declared_existing_emi": 0})
    b = build_evidence(APP, recs, registry)
    assert {"INV02_UNDISCLOSED_OBLIGATIONS", "CNF_EXISTING_EMI"} <= codes(b)
    assert b.resolved["existing_emi"].value == pytest.approx(15000)


def test_inflated_valuation_is_flagged_for_home_loans(registry):
    app = make_app(product="HOME", amount=4_000_000, tenure=240, rate=9.0, new_emi=36000)
    recs = clean_records(
        form={"declared_property_value": 5_000_000},
        property_valuation=rec("APPT0001", "property_valuation", "valuer_east", {"valuation_amount": 6_500_000}))
    b = build_evidence(app, recs, registry)
    assert {"INV05_VALUATION_ABOVE_OWNER_CLAIM", "CNF_PROPERTY_VALUE"} <= codes(b)
    assert b.resolved["property_value"].conservative_value == 5_000_000


def test_missing_documents_become_explicit_requests(registry):
    recs = clean_records(
        bank_statement=rec("APPT0001", "bank_statement", "aa_gateway_1", {"reason": "CONSENT_NOT_GRANTED"},
                           status="NOT_AVAILABLE"),
        income_proof=rec("APPT0001", "income_proof", "salary_slip_upload", {"reason": "DOCUMENT_NOT_SUBMITTED"},
                         status="NOT_AVAILABLE"),
        kyc=rec("APPT0001", "kyc", "ekyc_service", {"reason": "SERVICE_TIMEOUT"}, status="NOT_AVAILABLE"))
    b = build_evidence(APP, recs, registry)
    reqs = {m.required_by for m in b.missing}
    assert {"REQ_KYC", "REQ_INCOME_EVIDENCE"} <= reqs
    assert all(m.request_action for m in b.missing)
    assert {m.reason for m in b.missing} >= {"CONSENT_NOT_GRANTED", "SERVICE_TIMEOUT"}
    assert "kyc" in b.unavailable_sources


def test_home_loan_without_valuation_is_critical_gap(registry):
    app = make_app(product="HOME")
    recs = clean_records(property_valuation=rec("APPT0001", "property_valuation", "valuer_north",
                                                {"reason": "SITE_VISIT_PENDING"}, status="NOT_AVAILABLE"))
    gaps = build_evidence(app, recs, registry).missing
    assert any(m.required_by == "REQ_VALUATION" and m.severity == Severity.CRITICAL for m in gaps)


def test_registry_learns_and_persists(tmp_path, registry):
    before = registry.reliability("valuer_east")
    for _ in range(20):
        registry.update("valuer_east", was_correct=False, reason="inflated valuation")
    after = registry.reliability("valuer_east")
    assert after < before - 0.1
    path = tmp_path / "trust.json"
    registry.save(path)
    again = SourceTrustRegistry.load(path)
    assert again.reliability("valuer_east") == pytest.approx(after)
    assert again.version() == registry.version()


def test_lower_trust_changes_resolution(registry):
    # Two verified sources disagree with each other; trust decides who wins.
    recs = clean_records(
        income=90000,
        bank_statement=rec("APPT0001", "bank_statement", "aa_gateway_1",
                           {"avg_monthly_inflow": 50000, "emi_debits_monthly": 10000,
                            "bounce_count_6m": 0, "months_covered": 6}),
        income_proof=rec("APPT0001", "income_proof", "salary_slip_upload",
                         {"verified_monthly_income": 90000, "document_type": "SALARY_SLIP"}))
    first = build_evidence(APP, recs, registry).resolved["monthly_income"].value
    for _ in range(60):
        registry.update("salary_slip_upload", was_correct=False)
    second = build_evidence(APP, recs, registry).resolved["monthly_income"].value
    assert first > 80000 and second < 60000
