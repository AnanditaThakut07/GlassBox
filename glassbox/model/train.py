"""Train the risk model on the historical book.

Uses only what the lender could see (provider records resolved with the
day-one source registry) plus historical outcomes. Time-aware split: the first
18 history months train the model, the last 6 calibrate it and fit the
conformal threshold. A logistic-regression baseline is reported for honesty.

Run: ``python -m glassbox.model.train``
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from glassbox.evidence.builder import build_evidence
from glassbox.evidence.registry import SourceTrustRegistry
from glassbox.model.features import FEATURES, build_features
from glassbox.model.risk import RiskModel
from glassbox.world.generator import OUT_DIR
from glassbox.world.loader import load_applications, load_ground_truth, load_source_records

ROOT = Path(__file__).resolve().parents[2]
MODEL_DIR = ROOT / "artifacts" / "models"
MODEL_PATH = MODEL_DIR / "risk_model.joblib"
CALIBRATION_MONTHS = 6


def feature_frame(apps: pd.DataFrame, records: dict, registry: SourceTrustRegistry) -> pd.DataFrame:
    rows = []
    for app in apps.to_dict("records"):
        ev = build_evidence(app, records[app["application_id"]], registry)
        rows.append({"application_id": app["application_id"], **build_features(app, ev)})
    return pd.DataFrame(rows).set_index("application_id")


def train(data_dir: Path = OUT_DIR, model_path: Path = MODEL_PATH) -> dict:
    apps = load_applications(data_dir)
    truth = load_ground_truth(data_dir).set_index("application_id")
    records = load_source_records(data_dir)
    hist = apps[apps["split"] == "history"].sort_values("application_date")
    cohorts = sorted(hist["cohort"].unique())
    cal_cohorts = set(cohorts[-CALIBRATION_MONTHS:])

    X = feature_frame(hist, records, SourceTrustRegistry())
    y = truth.loc[X.index, "bad_6m"].astype(int).to_numpy()
    is_cal = hist.set_index("application_id").loc[X.index, "cohort"].isin(cal_cohorts).to_numpy()

    model = RiskModel().fit(X[~is_cal], y[~is_cal], X[is_cal], y[is_cal])
    model.metrics = {"calibration_window": model.evaluate(X[is_cal], y[is_cal])}

    # hindsight out-of-time check on the first live half-year (the simulator knows those
    # outcomes; the engine itself only learns them as they arrive)
    live = apps[(apps["split"] == "live") & (apps["live_month_index"] < 6)]
    X_live = feature_frame(live, records, SourceTrustRegistry())
    y_live = truth.loc[X_live.index, "bad_6m"].astype(int).to_numpy()
    model.metrics["hindsight_live_h1"] = model.evaluate(X_live, y_live)

    baseline = make_pipeline(SimpleImputer(strategy="median"), StandardScaler(),
                             LogisticRegression(max_iter=2000)).fit(X[~is_cal][FEATURES], y[~is_cal])
    # Baseline kept for transparency. LR needs imputation (which hides missing evidence),
    # so LightGBM with native NaN handling stays primary when the two are close.
    model.metrics["logistic_baseline_auc_hindsight_h1"] = round(
        float(roc_auc_score(y_live, baseline.predict_proba(X_live[FEATURES])[:, 1])), 4)
    model.metrics["n_train"], model.metrics["n_calibration"] = int((~is_cal).sum()), int(is_cal.sum())
    model.save(model_path)

    importance = pd.Series(model.primary.booster_.feature_importance("gain"), index=FEATURES)
    card = {
        "model_version": model.version,
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "target": "60+ DPD within 6 months of disbursal",
        "algorithm": "LightGBM (primary) + Platt calibration + 5-model bootstrap ensemble "
                     "+ 90% split-conformal sets + IsolationForest novelty",
        "training_window": f"{cohorts[0]} .. {cohorts[-CALIBRATION_MONTHS - 1]}",
        "calibration_window": f"{cohorts[-CALIBRATION_MONTHS]} .. {cohorts[-1]}",
        "features": FEATURES,
        "top_features_by_gain": (importance / importance.sum()).sort_values(ascending=False)
                                .head(10).round(4).to_dict(),
        "metrics": model.metrics,
        "missing_data_policy": "no imputation in the risk model; missing evidence stays NaN with explicit "
                               "indicator features",
        "limitations": [
            "Trained on synthetic data that mimics Indian retail lending; not a production credit model.",
            "Historical book outcomes are assumed observable for all applicants (no reject inference).",
            "Regime shifts after training (fraud rings, sector shocks) are not known to the model; the "
            "GlassBox learning loop is responsible for detecting them from outcomes.",
        ],
    }
    (model_path.parent / "model_card.json").write_text(json.dumps(card, indent=2))
    return card


if __name__ == "__main__":
    print(json.dumps(train(), indent=2))
