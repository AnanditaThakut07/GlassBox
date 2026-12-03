"""Learned decision confidence: P(the engine's own call turns out correct).

Trained on every past decision whose outcome has been observed, using the
``confidence_inputs`` recorded in its trace (risk, uncertainty, conflicts,
gaps, source trust, segment, ...). The structural (rule-of-thumb) confidence
is one of the inputs, so the model learns *corrections* to it. While few
outcomes are known the learned estimate is blended with the structural one,
so confidence can never jump on a handful of observations.

Safety guard (learning may never make automation riskier):

The confidence number itself always stays honest (calibrated). What the guard
controls is *automation*: whether a credit call that learning lifted over the
automation floor may be finalised without a human.

* A lifted credit call is automated only in a segment whose previously lifted
  calls turned out no worse than the calls the rule-of-thumb already automates
  there (``UNLOCK_TOLERANCE``). Otherwise it goes to a human.
* Never past a hard red flag (an unresolved severe conflict, a distrusted
  source, missing key evidence): a statistical model may not talk the engine
  out of its own evidence checks.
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
UNLOCK_TOLERANCE = 0.02  # lifted calls may err at most 2 points more often than already-automated ones
UNLOCK_MIN_N = 30        # and only once there are enough of them to judge
RED_FLAG_TRUST = 0.80


def segment_of(meta: dict[str, float]) -> str:
    prod = "HOME" if meta.get("is_home_loan", 0) >= 0.5 else "PERSONAL"
    emp = "GIG" if meta.get("employment_gig", 0) >= 0.5 else "SELF_EMPLOYED" if meta.get("employment_self", 0) >= 0.5 else "SALARIED"
    return f"{prod}/{emp}"


def red_flags(meta: dict[str, float]) -> list[str]:
    out = []
    if meta.get("n_unresolved_severe", 0) > 0:
        out.append("unresolved severe conflict")
    if meta.get("min_source_trust", 1.0) < RED_FLAG_TRUST:
        out.append(f"a source trusted below {RED_FLAG_TRUST:.0%}")
    if meta.get("n_missing_high", 0) > 0:
        out.append("key evidence missing")
    return out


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
            update_id: str = "", floor: float = 0.85) -> "LearnedConfidence":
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
        self.floor = floor
        self.unlock = self._unlock_report(metas, y, w if w is not None else np.ones(len(y)))
        return self

    def _unlock_report(self, metas, y, w) -> dict[str, dict[str, Any]]:
        """Per segment: may learning lift credit calls over the automation floor?"""
        self.unlock = {}
        acc: dict[str, dict[str, list[float]]] = {}
        for m, ok, wt in zip(metas, y, w):
            if m.get("extends_credit", 0) < 0.5:
                continue
            seg = segment_of(m)
            structural = float(m.get("structural_confidence", 0.5))
            a = acc.setdefault(seg, {"base": [0.0, 0.0, 0], "lifted": [0.0, 0.0, 0]})
            if structural >= self.floor:
                k = "base"
            elif self._blend(m)[0] >= self.floor:
                k = "lifted"
            else:
                continue
            a[k][0] += wt * (1 - ok)
            a[k][1] += wt
            a[k][2] += 1
        out = {}
        for seg, a in sorted(acc.items()):
            base = (a["base"][0] + 1) / (a["base"][1] + 20)          # smoothed error rates
            lifted = (a["lifted"][0] + 1) / (a["lifted"][1] + 20)
            ok = a["lifted"][2] >= UNLOCK_MIN_N and lifted <= base + UNLOCK_TOLERANCE
            out[seg] = {"allowed": bool(ok), "n_lifted": a["lifted"][2], "lifted_error": round(lifted, 4),
                        "automated_error": round(base, 4), "n_automated": a["base"][2]}
        return out

    def _blend(self, meta: dict[str, float]) -> tuple[float, float, float]:
        structural = float(meta.get("structural_confidence", 0.5))
        learned = float(self.model.predict_proba(self.scaler.transform([_row(meta)]))[0, 1])
        w = self.n_train / (self.n_train + BLEND_K)
        return min(0.995, max(0.005, w * learned + (1 - w) * structural)), learned, w

    @property
    def is_trained(self) -> bool:
        return self.model is not None

    def predict(self, meta: dict[str, float]) -> tuple[float, dict[str, Any]]:
        structural = float(meta.get("structural_confidence", 0.5))
        if not self.is_trained:
            return structural, {"method": "structural", "n_train": 0}
        blended, learned, w = self._blend(meta)
        block = None
        floor = getattr(self, "floor", 0.85)
        if meta.get("extends_credit", 0) >= 0.5 and structural < floor <= blended:   # learning lifted this call
            flags = red_flags(meta)
            seg = segment_of(meta)
            rule = getattr(self, "unlock", {}).get(seg)
            if flags:
                block = "learning may not automate past a red flag (" + ", ".join(flags) + ")"
            elif not (rule and rule["allowed"]):
                block = (f"learning has not yet proven it safe to automate lifted {seg} calls "
                         f"(they erred {rule['lifted_error']:.1%} vs {rule['automated_error']:.1%} for calls already "
                         f"automated, n={rule['n_lifted']})" if rule else
                         f"learning has no track record yet for lifted {seg} calls")
        return round(blended, 4), {
            "method": "blended", "structural": round(structural, 4), "learned": round(learned, 4),
            "learned_weight": round(w, 3), "n_train": self.n_train, "model_version": self.version,
            "automation_block": block}
