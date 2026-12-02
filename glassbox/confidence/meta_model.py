"""Learned decision confidence: P(the engine's own call turns out correct).

Trained on every past decision whose outcome has been observed, using the
``confidence_inputs`` recorded in its trace (risk, uncertainty, conflicts,
gaps, source trust, segment, ...). The structural (rule-of-thumb) confidence
is one of the inputs, so the model learns *corrections* to it. While few
outcomes are known the learned estimate is blended with the structural one,
so confidence can never jump on a handful of observations.
"""

from __future__ import annotations

import hashlib
import math
from typing import Any

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

FEATURES = ["structural_logit", "p_outcome_aligned", "risk", "distance_to_approve_threshold", "ensemble_std",
            "risk_band_width", "conformal_ambiguous", "novelty_percentile", "n_conflicts", "n_unresolved_severe",
            "n_missing", "n_missing_high", "min_source_trust", "mean_source_trust", "income_belief",
            "fragile_pass", "extends_credit", "is_home_loan", "employment_gig", "employment_self", "foir"]
BLEND_K = 300          # weight on the learned estimate = n / (n + BLEND_K)
RECENCY_HALF_LIFE = 6  # months


def _row(meta: dict[str, float]) -> list[float]:
    s = min(max(meta.get("structural_confidence", 0.5), 1e-4), 1 - 1e-4)
    m = {**meta, "structural_logit": math.log(s / (1 - s))}
    return [float(m.get(f, 0.0)) for f in FEATURES]


class LearnedConfidence:
    def __init__(self):
        self.scaler: StandardScaler | None = None
        self.model: LogisticRegression | None = None
        self.n_train = 0
        self.version = "structural-v1"
        self.coefficients: dict[str, float] = {}

    def fit(self, metas: list[dict[str, float]], correct: list[bool], ages_months: list[float] | None = None,
            update_id: str = "") -> "LearnedConfidence":
        y = np.asarray(correct, dtype=int)
        if len(y) < 50 or y.min() == y.max():
            return self
        X = np.asarray([_row(m) for m in metas])
        w = None
        if ages_months is not None:
            w = 0.5 ** (np.asarray(ages_months, float) / RECENCY_HALF_LIFE)
        self.scaler = StandardScaler().fit(X)
        self.model = LogisticRegression(C=0.5, max_iter=2000).fit(self.scaler.transform(X), y, sample_weight=w)
        self.n_train = int(len(y))
        self.coefficients = {f: round(float(c), 4) for f, c in zip(FEATURES, self.model.coef_[0])}
        digest = hashlib.sha256(np.round(self.model.coef_, 6).tobytes()).hexdigest()[:8]
        self.version = f"learned-conf-{update_id or 'x'}-n{self.n_train}-{digest}"
        return self

    @property
    def is_trained(self) -> bool:
        return self.model is not None

    def predict(self, meta: dict[str, float]) -> tuple[float, dict[str, Any]]:
        structural = float(meta.get("structural_confidence", 0.5))
        if not self.is_trained:
            return structural, {"method": "structural", "n_train": 0}
        learned = float(self.model.predict_proba(self.scaler.transform([_row(meta)]))[0, 1])
        w = self.n_train / (self.n_train + BLEND_K)
        blended = w * learned + (1 - w) * structural
        return round(min(0.995, max(0.005, blended)), 4), {
            "method": "blended", "structural": round(structural, 4), "learned": round(learned, 4),
            "learned_weight": round(w, 3), "n_train": self.n_train, "model_version": self.version}
