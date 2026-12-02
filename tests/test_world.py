import copy

import pandas as pd
import pytest

from glassbox.world.generator import LendingWorld, emi, load_world_config, write_world
from glassbox.world.loader import load_applications, load_ground_truth, load_source_records

SOURCES = {"application_form", "credit_bureau", "bank_statement", "income_proof",
           "employer_verification", "kyc", "property_valuation"}


def small_config(seed: int = 7) -> dict:
    cfg = copy.deepcopy(load_world_config())
    cfg["seed"] = seed
    cfg["calendar"].update(history_months=3, history_apps_per_month=120,
                           live_months=12, live_apps_per_month=120)
    return cfg


@pytest.fixture(scope="module")
def world():
    return LendingWorld(small_config()).generate()


def test_emi_matches_standard_formula():
    assert emi(100000, 12, 12) == pytest.approx(8884.88, abs=0.01)
    assert emi(120000, 0, 12) == pytest.approx(10000)


def test_generation_is_deterministic():
    a1, r1, t1 = LendingWorld(small_config(3)).generate()
    a2, r2, t2 = LendingWorld(small_config(3)).generate()
    pd.testing.assert_frame_equal(a1, a2)
    pd.testing.assert_frame_equal(t1, t2)
    assert r1 == r2


def test_every_application_has_one_record_per_source(world):
    apps, records, _ = world
    by_app: dict[str, set] = {}
    for r in records:
        by_app.setdefault(r["application_id"], set()).add(r["source"])
    assert len(by_app) == len(apps)
    assert all(s == SOURCES for s in by_app.values())


def test_records_carry_provenance(world):
    _, records, _ = world
    for r in records:
        assert r["record_id"] and r["status"] in {"RECEIVED", "NOT_AVAILABLE", "NOT_APPLICABLE"}
        if r["status"] == "RECEIVED":
            assert r["provider"] and r["observed_at"]


def test_hidden_truth_never_leaks_into_evidence(world):
    _, records, _ = world
    banned = {"true_", "pd_true", "bad_6m", "identity_fraud", "income_inflated", "slip_forged"}
    for r in records:
        for key in r["payload"]:
            assert not any(key.startswith(b) for b in banned), key


def test_bad_rate_is_realistic(world):
    _, _, truth = world
    assert 0.04 < truth["bad_6m"].mean() < 0.20


def test_applicants_lie_and_records_show_it(world):
    apps, records, truth = world
    inflated = set(truth.loc[truth["income_inflated"], "application_id"])
    assert inflated, "world should contain income inflators"
    forms = {r["application_id"]: r["payload"] for r in records if r["source"] == "application_form"}
    t = truth.set_index("application_id")
    for app_id in list(inflated)[:50]:
        assert forms[app_id]["declared_monthly_income"] > t.loc[app_id, "true_monthly_income"]


def test_gig_shock_regime_shift_raises_true_risk():
    cfg = small_config(11)
    apps, _, truth = LendingWorld(cfg).generate()
    m = apps.merge(truth, on="application_id")
    gig_live = m[(m["employment_type"] == "GIG") & (m["split"] == "live")]
    before = gig_live[gig_live["live_month_index"] < 9]["pd_true"].mean()
    after = gig_live[gig_live["live_month_index"] >= 9]["pd_true"].mean()
    assert after > before * 1.3


def test_write_and_load_roundtrip(tmp_path):
    meta = write_world(tmp_path, small_config(5))
    apps = load_applications(tmp_path)
    recs = load_source_records(tmp_path)
    truth = load_ground_truth(tmp_path)
    assert meta["n_applications"] == len(apps) == len(truth) == len(recs)
