"""Source trust registry: Bayesian (Beta) reliability belief per provider.

Day-one beliefs come from ``source_registry.yaml``. The learning loop calls
:meth:`SourceTrustRegistry.update` whenever a post-decision outcome shows that
a provider's claim was right or wrong, so trust moves with evidence instead of
being hard-coded.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import yaml

REGISTRY_PATH = Path(__file__).with_name("source_registry.yaml")


class SourceTrustRegistry:
    def __init__(self, config: dict[str, Any] | None = None):
        if config is None:
            with open(REGISTRY_PATH) as fh:
                config = yaml.safe_load(fh)
        self.config = config
        self.sources: dict[str, dict[str, Any]] = config["sources"]
        self.stale_trust_factor: float = config.get("stale_trust_factor", 0.6)
        self.beliefs: dict[str, dict[str, float]] = {
            name: {"alpha": float(p["alpha"]), "beta": float(p["beta"])}
            for name, p in config["providers"].items()
        }
        self.prior = copy.deepcopy(self.beliefs)
        self.updates: list[dict[str, Any]] = []

    # ---------------------------------------------------------------- reading
    def reliability(self, provider: str | None) -> float:
        if provider is None or provider not in self.beliefs:
            return 0.5
        b = self.beliefs[provider]
        return b["alpha"] / (b["alpha"] + b["beta"])

    def uncertainty(self, provider: str) -> float:
        """Std-dev of the Beta belief — shrinks as evidence accumulates."""
        b = self.beliefs[provider]
        a, c = b["alpha"], b["beta"]
        n = a + c
        return (a * c / (n * n * (n + 1))) ** 0.5

    def max_fresh_days(self, source: str) -> int | None:
        return self.sources.get(source, {}).get("max_fresh_days")

    def is_self_declared(self, source: str) -> bool:
        return bool(self.sources.get(source, {}).get("self_declared", False))

    def snapshot(self) -> dict[str, dict[str, float]]:
        return {
            p: {"reliability": round(self.reliability(p), 4),
                "uncertainty": round(self.uncertainty(p), 4),
                "n_observations": round(b["alpha"] + b["beta"] - sum(self.prior[p].values()), 2)}
            for p, b in self.beliefs.items()
        }

    def version(self) -> str:
        payload = json.dumps(self.beliefs, sort_keys=True).encode()
        return "trust-" + hashlib.sha256(payload).hexdigest()[:12]

    # --------------------------------------------------------------- learning
    def update(self, provider: str, was_correct: bool, weight: float = 1.0,
               reason: str = "", at: str | None = None) -> None:
        if provider not in self.beliefs:
            return
        key = "alpha" if was_correct else "beta"
        self.beliefs[provider][key] += weight
        self.updates.append({"provider": provider, "was_correct": was_correct,
                             "weight": weight, "reason": reason, "at": at,
                             "reliability_after": round(self.reliability(provider), 4)})

    def decay(self, factor: float = 0.98) -> None:
        """Forget slowly so trust can react to regime shifts (keeps prior mass as floor)."""
        for p, b in self.beliefs.items():
            prior_n = sum(self.prior[p].values())
            n = b["alpha"] + b["beta"]
            if n * factor < prior_n:
                continue
            b["alpha"] *= factor
            b["beta"] *= factor

    # ------------------------------------------------------------ persistence
    def to_dict(self) -> dict[str, Any]:
        return {"config": self.config, "beliefs": self.beliefs, "updates": self.updates}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SourceTrustRegistry":
        reg = cls(data["config"])
        reg.beliefs = data["beliefs"]
        reg.updates = data.get("updates", [])
        return reg

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=2))

    @classmethod
    def load(cls, path: Path) -> "SourceTrustRegistry":
        return cls.from_dict(json.loads(path.read_text()))
