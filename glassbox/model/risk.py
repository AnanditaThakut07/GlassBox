"""Risk model: P(borrower goes 60+ DPD within 6 months).

One calibrated LightGBM is the primary scorer. Around it:

* a bootstrap ensemble measures *epistemic* uncertainty (do models trained on
  slightly different data agree on this case?),
* class-conditional split-conformal prediction sets (80 % per class) say whether the case is
  statistically ambiguous ({good, bad} both plausible),
* an isolation-forest novelty score flags applicants unlike anything in the
  training book, and
* TreeSHAP gives per-feature contributions, later mapped back to facts.
"""

from __future__ import annotations

import hashlib
import json
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
import shap
from sklearn.ensemble import IsolationForest
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

from glassbox.model.features import FEATURES

# Credit-risk practice: shallow trees + monotone constraints so that, e.g., a
# higher bureau score can never *increase* predicted risk. Keeps the model
# explainable and beat both a deeper LightGBM and a logistic baseline out-of-time.
MONOTONE = {"bureau_score": -1, "foir": 1, "dpd_events_12m": 1, "bounce_count_6m": 1, "enquiries_6m": 1,
            "loan_to_income": 1, "identity_verified": -1, "employment_confirmed": -1, "ltv": 1}
LGBM_PARAMS = dict(n_estimators=1200, learning_rate=0.015, num_leaves=3, max_depth=2,
                   min_child_samples=60, subsample=0.8, subsample_freq=1, colsample_bytree=0.8,
                   reg_lambda=2.0, monotone_constraints=[MONOTONE.get(f, 0) for f in FEATURES], verbose=-1)
N_ENSEMBLE = 5
CONFORMAL_ALPHA = 0.20   # 80 % per-class coverage keeps the ambiguity band informative


def expected_calibration_error(y: np.ndarray, p: np.ndarray, n_bins: int = 10) -> float:
    """ECE with equal-width bins (as in LoanScope's calibration module)."""
    y, p = np.asarray(y, float), np.asarray(p, float)
    bins = np.linspace(0, 1, n_bins + 1)
    ece = 0.0
    for lo, hi in zip(bins[:-1], bins[1:]):
        m = (p > lo) & (p <= hi) if lo > 0 else (p >= lo) & (p <= hi)
        if m.any():
            ece += m.mean() * abs(y[m].mean() - p[m].mean())
    return float(ece)


def _logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


@dataclass
class RiskModel:
    primary: lgb.LGBMClassifier | None = None
    ensemble: list[lgb.LGBMClassifier] = field(default_factory=list)
    calibrator: LogisticRegression | None = None
    conformal_q_good: float = 0.0   # class-conditional (Mondrian) thresholds
    conformal_q_bad: float = 0.0
    novelty: IsolationForest | None = None
    novelty_medians: dict[str, float] = field(default_factory=dict)
    novelty_ref: np.ndarray | None = None
    metrics: dict[str, Any] = field(default_factory=dict)
    version: str = "untrained"

    # --------------------------------------------------------------- training
    def fit(self, X_tr: pd.DataFrame, y_tr: np.ndarray, X_cal: pd.DataFrame, y_cal: np.ndarray,
            seed: int = 42) -> "RiskModel":
        X_tr, X_cal = X_tr[FEATURES], X_cal[FEATURES]
        self.primary = lgb.LGBMClassifier(**LGBM_PARAMS, random_state=seed).fit(X_tr, y_tr)

        raw_cal = self.primary.predict_proba(X_cal)[:, 1]
        self.calibrator = LogisticRegression(C=1e3).fit(_logit(raw_cal).reshape(-1, 1), y_cal)

        rng = np.random.default_rng(seed)
        self.ensemble = []
        for k in range(N_ENSEMBLE):
            idx = rng.integers(0, len(X_tr), len(X_tr))
            m = lgb.LGBMClassifier(**LGBM_PARAMS, random_state=seed + k + 1)
            self.ensemble.append(m.fit(X_tr.iloc[idx], y_tr[idx]))

        # Mondrian conformal: one threshold per class, so each class gets 90 %
        # coverage even at a ~9 % base rate (plain split conformal never says
        # "ambiguous" under that imbalance).
        p_cal = self._calibrate(raw_cal)

        def q(scores: np.ndarray) -> float:
            n = len(scores)
            return float(np.quantile(scores, min(1.0, np.ceil((n + 1) * (1 - CONFORMAL_ALPHA)) / n)))

        self.conformal_q_good = q(p_cal[y_cal == 0])          # nonconformity of "good" = p
        self.conformal_q_bad = q(1 - p_cal[y_cal == 1])       # nonconformity of "bad" = 1 - p

        self.novelty_medians = X_tr.median().to_dict()
        X_imp = X_tr.fillna(self.novelty_medians)  # imputation only for the novelty detector
        self.novelty = IsolationForest(n_estimators=200, random_state=seed).fit(X_imp)
        self.novelty_ref = np.sort(-self.novelty.score_samples(X_imp))

        self.version = self._fingerprint(X_tr, y_tr)
        return self

    def _fingerprint(self, X: pd.DataFrame, y: np.ndarray) -> str:
        h = hashlib.sha256()
        h.update(json.dumps(LGBM_PARAMS, sort_keys=True).encode())
        h.update(pd.util.hash_pandas_object(X.fillna(-999), index=False).values.tobytes())
        h.update(np.asarray(y).tobytes())
        return "risk-" + h.hexdigest()[:12]

    # -------------------------------------------------------------- inference
    def _calibrate(self, raw: np.ndarray) -> np.ndarray:
        return self.calibrator.predict_proba(_logit(raw).reshape(-1, 1))[:, 1]

    def predict(self, X: pd.DataFrame) -> pd.DataFrame:
        X = X[FEATURES]
        p = self._calibrate(self.primary.predict_proba(X)[:, 1])
        ens = np.column_stack([self._calibrate(m.predict_proba(X)[:, 1]) for m in self.ensemble])
        novelty_raw = -self.novelty.score_samples(X.fillna(self.novelty_medians))
        novelty_pct = np.searchsorted(self.novelty_ref, novelty_raw) / len(self.novelty_ref)
        in_set_bad = (1 - p) <= self.conformal_q_bad
        in_set_good = p <= self.conformal_q_good
        conformal = np.where(in_set_bad & in_set_good, "AMBIGUOUS",
                             np.where(in_set_bad, "BAD", np.where(in_set_good, "GOOD", "EMPTY")))
        return pd.DataFrame({
            "risk": p,
            "risk_low": np.minimum(p, ens.min(axis=1)),
            "risk_high": np.maximum(p, ens.max(axis=1)),
            "ensemble_std": ens.std(axis=1),
            "conformal_set": conformal,
            "novelty_percentile": novelty_pct,
        }, index=X.index)

    def predict_one(self, x: dict[str, float]) -> dict[str, Any]:
        return self.predict(pd.DataFrame([x])).iloc[0].to_dict()

    def explain(self, x: dict[str, float], top_k: int | None = None) -> list[dict[str, Any]]:
        """Per-feature SHAP contributions (log-odds) for one case, largest first."""
        X = pd.DataFrame([x])[FEATURES]
        explainer = self.__dict__.get("_explainer")
        if explainer is None:
            explainer = shap.TreeExplainer(self.primary)
            self.__dict__["_explainer"] = explainer
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            sv = explainer.shap_values(X)
        sv = np.asarray(sv[1] if isinstance(sv, list) else sv)
        sv = sv[0, :, 1] if sv.ndim == 3 else sv[0]
        rows = [{"feature": f, "value": None if pd.isna(v) else round(float(v), 4),
                 "contribution": round(float(s), 4),
                 "direction": "INCREASES_RISK" if s > 0 else "DECREASES_RISK"}
                for f, v, s in zip(FEATURES, X.iloc[0], sv)]
        rows.sort(key=lambda r: abs(r["contribution"]), reverse=True)
        return rows[:top_k] if top_k else rows

    # ------------------------------------------------------------- evaluation
    def evaluate(self, X: pd.DataFrame, y: np.ndarray) -> dict[str, float]:
        out = self.predict(X)
        p = out["risk"].to_numpy()
        coverage = np.mean([(lbl == 1 and s in ("BAD", "AMBIGUOUS")) or (lbl == 0 and s in ("GOOD", "AMBIGUOUS"))
                            for lbl, s in zip(y, out["conformal_set"])])
        return {"auc": round(float(roc_auc_score(y, p)), 4),
                "pr_auc": round(float(average_precision_score(y, p)), 4),
                "brier": round(float(brier_score_loss(y, p)), 4),
                "ece": round(expected_calibration_error(y, p), 4),
                "conformal_coverage": round(float(coverage), 4),
                "ambiguous_share": round(float((out["conformal_set"] == "AMBIGUOUS").mean()), 4),
                "base_rate": round(float(np.mean(y)), 4)}

    # ------------------------------------------------------------ persistence
    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.__dict__.pop("_explainer", None)   # cache only, rebuilt on demand
        joblib.dump(self, path)

    @staticmethod
    def load(path: Path) -> "RiskModel":
        return joblib.load(path)
