import copy

import pytest

from glassbox.evidence.registry import SourceTrustRegistry
from glassbox.model.risk import RiskModel
from glassbox.model.train import feature_frame
from glassbox.world.generator import LendingWorld, load_world_config


@pytest.fixture(scope="session")
def small_world():
    cfg = copy.deepcopy(load_world_config())
    cfg["calendar"].update(history_months=12, history_apps_per_month=250, live_months=12, live_apps_per_month=60)
    apps, records, truth = LendingWorld(cfg).generate()
    grouped: dict = {}
    for r in records:
        grouped.setdefault(r["application_id"], []).append(r)
    return apps, grouped, truth


@pytest.fixture(scope="session")
def risk_model(small_world):
    apps, grouped, truth = small_world
    hist = apps[apps["split"] == "history"]
    X = feature_frame(hist, grouped, SourceTrustRegistry())
    y = truth.set_index("application_id").loc[X.index, "bad_6m"].astype(int).to_numpy()
    cut = int(len(X) * 0.7)
    return RiskModel().fit(X.iloc[:cut], y[:cut], X.iloc[cut:], y[cut:])
