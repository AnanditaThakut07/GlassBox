"""Load the generated world.

The engine-facing loaders (`load_applications`, `load_source_records`) expose
only what a lender could really see. `load_ground_truth` is for the outcome
simulator and evaluation code only.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

import pandas as pd

from glassbox.world.generator import OUT_DIR


def load_applications(data_dir: Path = OUT_DIR, split: str | None = None) -> pd.DataFrame:
    apps = pd.read_csv(data_dir / "applications.csv")
    return apps[apps["split"] == split].reset_index(drop=True) if split else apps


def load_source_records(data_dir: Path = OUT_DIR, ids: set[str] | None = None) -> dict[str, list[dict[str, Any]]]:
    """Return provider records grouped by application_id (optionally only for ``ids``)."""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    with open(data_dir / "source_records.jsonl") as fh:
        for line in fh:
            rec = json.loads(line)
            if ids is None or rec["application_id"] in ids:
                grouped[rec["application_id"]].append(rec)
    return dict(grouped)


def load_ground_truth(data_dir: Path = OUT_DIR, ids: set[str] | None = None) -> pd.DataFrame:
    """Hidden truth. Never pass this to the decision engine."""
    truth = pd.read_csv(data_dir / "ground_truth.csv")
    return truth[truth["application_id"].isin(ids)].reset_index(drop=True) if ids is not None else truth
