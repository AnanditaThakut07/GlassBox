import copy
import math

import numpy as np
import pytest

from glassbox.evidence.builder import build_evidence
from glassbox.evidence.registry import SourceTrustRegistry
from glassbox.model.explain import attribute_to_evidence
from glassbox.model.features import FEATURES, build_features
from glassbox.model.risk import RiskModel, expected_calibration_error
from glassbox.model.train import feature_frame
from glassbox.world.generator import LendingWorld, load_world_config
from tests.helpers import clean_records, make_app, rec


@pytest.fixture(scope="module")
def trained():
    cfg = copy.deepcopy(load_world_config())
    cfg["calendar"].update(history_months=12, history_apps_per_month=250, live_months=1, live_apps_per_month=10)
    apps, records, truth = LendingWorld(cfg).generate()
    grouped: dict = {}
    for r in records:
        grouped.setdefault(r["application_id"], []).append(r)
    hist = apps[apps["split"] == "history"]
    X = feature_frame(hist, grouped, SourceTrustRegistry())
    y = truth.set_index("application_id").loc[X.index, "bad_6m"].astype(int).to_numpy()
    cut = int(len(X) * 0.7)
    model = RiskModel().fit(X.iloc[:cut], y[:cut], X.iloc[cut:], y[cut:])
    return model, X.iloc[cut:], y[cut:]


def test_ece_is_zero_for_perfect_calibration():
    p = np.array([0.0, 0.0, 1.0, 1.0])
    assert expected_calibration_error(np.array([0, 0, 1, 1]), p) == 0


def test_missing_evidence_stays_missing_in_features():
    recs = clean_records(credit_bureau=rec("APPT0001", "credit_bureau", "bureau_beta",
                                           {"reason": "NO_HIT_THIN_FILE"}, status="NOT_AVAILABLE"))
    ev = build_evidence(make_app(), recs, SourceTrustRegistry())
    x = build_features(make_app(), ev)
    assert math.isnan(x["bureau_score"])      # not silently 0
    assert x["bureau_missing"] == 1.0
    assert set(x) == set(FEATURES)


def test_model_is_useful_and_calibrated(trained):
    model, X_cal, y_cal = trained
    m = model.evaluate(X_cal, y_cal)
    assert m["auc"] > 0.7
    assert m["ece"] < 0.06
    assert model.version.startswith("risk-")


def test_prediction_has_uncertainty_outputs(trained):
    model, X_cal, _ = trained
    out = model.predict_one(X_cal.iloc[0].to_dict())
    assert 0 <= out["risk_low"] <= out["risk"] <= out["risk_high"] <= 1
    assert out["conformal_set"] in {"GOOD", "BAD", "AMBIGUOUS", "EMPTY"}
    assert 0 <= out["novelty_percentile"] <= 1


def test_monotone_bureau_score(trained):
    model, X_cal, _ = trained
    x = X_cal.iloc[0].to_dict()
    risks = [model.predict_one({**x, "bureau_score": s})["risk"] for s in (560, 660, 760, 860)]
    assert all(a >= b - 1e-9 for a, b in zip(risks, risks[1:]))


def test_extreme_profile_is_novel(trained):
    model, X_cal, _ = trained
    x = X_cal.iloc[0].to_dict()
    weird = {**x, "monthly_income": 9e6, "foir": 3.5, "loan_to_income": 40, "enquiries_6m": 30}
    assert model.predict_one(weird)["novelty_percentile"] > 0.95


def test_explanations_map_back_to_providers(trained):
    model, _, _ = trained
    app = make_app()
    ev = build_evidence(app, clean_records(income=40000, emi=15000), SourceTrustRegistry())
    x = build_features(app, ev)
    contribs = model.explain(x)
    assert {c["feature"] for c in contribs} == set(FEATURES)
    facts = attribute_to_evidence(contribs, ev)
    providers = {f["provider"] for f in facts}
    assert {"payroll_api", "bureau_alpha"} & providers
    assert all("via_features" in f and f["via_features"] for f in facts)
