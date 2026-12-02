"""Segment monitoring and credibility-weighted risk recalibration.

For every segment (product x employment type) we track, over a rolling window
of observed outcomes, the mean predicted risk and the observed bad rate. When
outcomes persistently run above (or below) predictions, a logit shift is
applied to future scores in that segment — shrunk towards zero by credibility
weight n / (n + K), so a handful of defaults cannot swing decisions. This is
the automated version of the "post-model adjustment" risk teams apply by hand,
and it is recorded in every affected trace.
"""

from __future__ import annotations

import math
from collections import defaultdict, deque
from typing import Any

CREDIBILITY_K = 60
WINDOW = 200                   # most recent observed outcomes per segment (recency)
MIN_N = 40
MAX_SHIFT = 1.5                # cap on the logit adjustment


def _logit(p: float) -> float:
    p = min(max(p, 1e-4), 1 - 1e-4)
    return math.log(p / (1 - p))


def _sigmoid(z: float) -> float:
    return 1 / (1 + math.exp(-z))


class SegmentCalibrator:
    def __init__(self):
        self.obs: dict[str, deque] = defaultdict(lambda: deque(maxlen=WINDOW))
        self.shifts: dict[str, float] = {}
        self.version = "overlay-v0"
        self.history: list[dict[str, Any]] = []

    def observe(self, segment: str, predicted_risk: float, bad: bool) -> None:
        self.obs[segment].append((predicted_risk, bad))

    def stats(self) -> dict[str, dict[str, float]]:
        out = {}
        for seg, rows in self.obs.items():
            n = len(rows)
            if n == 0:
                continue
            pred = sum(r for r, _ in rows) / n
            bad = sum(1 for _, b in rows if b) / n
            out[seg] = {"n": n, "mean_predicted_risk": round(pred, 4), "observed_bad_rate": round(bad, 4),
                        "shift": round(self.shifts.get(seg, 0.0), 4)}
        return out

    def refit(self, update_id: str = "", at: str | None = None) -> dict[str, float]:
        new = {}
        for seg, s in self.stats().items():
            if s["n"] < MIN_N:
                continue
            raw = _logit(max(s["observed_bad_rate"], 0.005)) - _logit(max(s["mean_predicted_risk"], 0.005))
            cred = s["n"] / (s["n"] + CREDIBILITY_K)
            shift = max(-MAX_SHIFT, min(MAX_SHIFT, raw * cred))
            if abs(shift) >= 0.1:
                new[seg] = round(shift, 4)
        self.shifts = new
        self.version = f"overlay-{update_id or 'x'}"
        self.history.append({"at": at, "update_id": update_id, "shifts": dict(new)})
        return new

    def adjust(self, segment: str, risk: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
        shift = self.shifts.get(segment)
        if not shift:
            return risk, None
        out = dict(risk)
        for k in ("risk", "risk_low", "risk_high"):
            out[k] = _sigmoid(_logit(float(risk[k])) + shift)
        return out, {"segment": segment, "logit_shift": shift, "raw_risk": round(float(risk["risk"]), 4),
                     "adjusted_risk": round(out["risk"], 4), "overlay_version": self.version}
