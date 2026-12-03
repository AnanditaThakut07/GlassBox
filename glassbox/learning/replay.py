"""Time replay: does GlassBox actually get better from its own outcomes?

Walks the live stream month by month. In each month every application is
decided; at month end, every outcome whose date has passed is fed back, and
(for the learning arm) the learning loop updates trust, segment overlays and
the confidence model before the next month is decided.

Two arms run on identical applications and identical simulated outcomes:

* STATIC   — the day-one engine, never updated (a conventional pipeline)
* LEARNING — the same engine with the GlassBox learning loop switched on

Both are scored in hindsight against the hidden ground truth. Results are
written to ``artifacts/replay/`` and ``docs/results.md``.

Run: ``python -m glassbox.learning.replay``
"""

from __future__ import annotations

import copy
import json
import shutil
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from glassbox.decision.engine import DecisionEngine
from glassbox.evidence.registry import SourceTrustRegistry
from glassbox.learning.loop import LearningLoop
from glassbox.model.risk import RiskModel, expected_calibration_error
from glassbox.model.train import MODEL_PATH
from glassbox.outcomes.comparator import automated_was_correct
from glassbox.outcomes.investigation import audit_provider_claims, findings_from_truth
from glassbox.outcomes.simulator import OutcomeSimulator
from glassbox.trace.schema import Verdict
from glassbox.trace.store import AuditLedger
from glassbox.world.generator import OUT_DIR, load_world_config
from glassbox.world.loader import load_applications, load_ground_truth, load_source_records

ROOT = Path(__file__).resolve().parents[2]
REPLAY_DIR = ROOT / "artifacts" / "replay"
LEDGER_PATH = ROOT / "artifacts" / "ledger.db"
DOCS = ROOT / "docs"

# Illustrative lender economics. A 60+ DPD loan is not a total loss (cures, recoveries):
# expected loss ~30% of the sanctioned amount. A good loan earns ~6% net margin over its life.
# Break-even risk = 0.06 / (0.30 + 0.06) ~ 17%, so the 12% approval threshold keeps a safety buffer.
LOSS_GIVEN_BAD = 0.30        # expected share of the sanctioned amount lost on a bad loan
MARGIN_ON_GOOD = 0.06        # lifetime net margin earned on a good loan
HUMAN_REVIEW_COST = 1500.0   # ₹ per escalated / documents-chased file


def provider_true_reliability(apps: pd.DataFrame, records: dict, truth: pd.DataFrame) -> pd.DataFrame:
    """Empirical share of each provider's files whose claims were all correct, per live month."""
    T = truth.set_index("application_id")
    rows = []
    for a in apps.to_dict("records"):
        t = T.loc[a["application_id"]]
        audit = audit_provider_claims(records[a["application_id"]], findings_from_truth(t.to_dict()),
                                      t["employment_type"])
        by: dict[str, bool] = {}
        for c in audit:
            by[c["provider"]] = by.get(c["provider"], True) and c["correct"]
        for p, ok in by.items():
            rows.append({"month": a["live_month_index"], "provider": p, "correct": ok})
    return pd.DataFrame(rows)


def run_arm(name: str, learn: bool, apps: pd.DataFrame, records: dict, truth: pd.DataFrame,
            model: RiskModel, ledger: AuditLedger | None) -> dict[str, Any]:
    engine = DecisionEngine(model, SourceTrustRegistry())
    loop = LearningLoop(engine, ledger, learn_trust=learn, learn_confidence=learn, learn_segments=learn)
    sim = OutcomeSimulator(truth, seed=11)
    T = truth.set_index("application_id")
    pending: list[tuple[str, dict, list, Any, Any]] = []   # (outcome_date, app, records, trace, outcome)
    decisions: list[dict[str, Any]] = []
    trust_path: list[dict[str, Any]] = []
    months = sorted(apps["live_month_index"].unique())
    t0 = time.time()

    for m in months:
        cohort = apps[apps["live_month_index"] == m].sort_values("application_date")
        for a in cohort.to_dict("records"):
            recs = records[a["application_id"]]
            tr = engine.decide(a, recs)
            if ledger is not None:
                ledger.record_trace(tr)
            out = sim.observe(tr)
            pending.append((out.observed_at, a, recs, tr, out))
            t = T.loc[a["application_id"]]
            bad = bool(t["bad_6m"])
            d = tr.decision
            booked_by_engine = d.verdict.extends_credit
            booked_final = booked_by_engine or (out.final_action == "BOOKED")
            amount = d.counter_offer_amount or a["requested_amount"]
            value = 0.0
            if booked_final:
                value = -LOSS_GIVEN_BAD * amount if bad else MARGIN_ON_GOOD * amount
            if d.verdict in (Verdict.ESCALATE_TO_HUMAN, Verdict.INSUFFICIENT_EVIDENCE):
                value -= HUMAN_REVIEW_COST
            decisions.append({
                "arm": name, "month": m, "application_id": a["application_id"], "verdict": d.verdict.value,
                "automated_verdict": d.automated_verdict.value, "confidence": d.decision_confidence,
                "risk": tr.uncertainty.risk, "bad": bad, "pd_true": float(t["pd_true"]),
                "employment": t["employment_type"], "product": a["product"],
                "automated_correct": automated_was_correct(d.automated_verdict, bad),
                "escalated": d.verdict in (Verdict.ESCALATE_TO_HUMAN, Verdict.INSUFFICIENT_EVIDENCE),
                "booked_by_engine": booked_by_engine, "booked_final": booked_final, "value": value,
                "amount": amount})

        month_end = (pd.Timestamp(cohort["application_date"].min()) + pd.offsets.MonthEnd(0)).strftime("%Y-%m-%d")
        arrived = [p for p in pending if p[0] <= month_end]
        pending = [p for p in pending if p[0] > month_end]
        for _, a, recs, tr, out in arrived:
            loop.process_outcome(a, recs, tr, out)
        summary = loop.update(month_end) if learn else {"update_id": None}
        snap = engine.registry.snapshot()
        trust_path.append({"month": int(m), **{p: v["reliability"] for p, v in snap.items()}})
        print(f"  [{name}] month {m:2d}: {len(cohort)} decided, {len(arrived)} outcomes in, "
              f"{len(loop.attributions)} attributions so far ({time.time() - t0:.0f}s)", flush=True)

    df = pd.DataFrame(decisions)
    causes: dict[str, float] = defaultdict(float)
    for at in loop.attributions:
        for b in at["blame"]:
            causes[b["cause"]] += b["share"]
    return {"decisions": df, "trust_path": pd.DataFrame(trust_path), "attributions": loop.attributions,
            "causes": dict(causes), "segment_history": loop.segments.history,
            "confidence_model": loop.confidence.version, "registry": engine.registry.snapshot(),
            "policy_recommendations": loop.policy_recommendations(),
            "automation_guard": getattr(loop.confidence, "unlock", {})}


def cohort_metrics(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (arm, m), g in df.groupby(["arm", "month"]):
        conf, ok = g["confidence"].to_numpy(), g["automated_correct"].astype(float).to_numpy()
        credit = g[g["booked_by_engine"]]
        esc = g[g["escalated"]]
        hi = g[g["confidence"] >= 0.8]
        rows.append({
            "arm": arm, "month": m, "n": len(g),
            "auto_approval_rate": round(len(credit) / len(g), 4),
            "bad_rate_auto_approved": round(credit["bad"].mean(), 4) if len(credit) else np.nan,
            "escalation_rate": round(len(esc) / len(g), 4),
            "escalation_precision": round(1 - esc["automated_correct"].mean(), 4) if len(esc) else np.nan,
            "confidence_ece": round(expected_calibration_error(ok, conf), 4),
            "overconfidence_gap": round(float(hi["confidence"].mean() - hi["automated_correct"].mean()), 4)
            if len(hi) else np.nan,
            "confidence_brier": round(float(np.mean((conf - ok) ** 2)), 4),
            "value_per_1000_apps_lakh": round(g["value"].sum() / len(g) * 1000 / 1e5, 2),
        })
    return pd.DataFrame(rows)


def trust_error(trust_path: pd.DataFrame, true_rel: pd.DataFrame) -> pd.DataFrame:
    rows = []
    providers = [c for c in trust_path.columns if c != "month"]
    for _, r in trust_path.iterrows():
        m = r["month"]
        window = true_rel[(true_rel["month"] <= m) & (true_rel["month"] > m - 3)]
        truth = window.groupby("provider")["correct"].mean()
        errs = {p: abs(r[p] - truth[p]) for p in providers if p in truth.index}
        rows.append({"month": m, "mean_abs_error": round(float(np.mean(list(errs.values()))), 4), **{
            f"err_{p}": round(e, 4) for p, e in errs.items()}})
    return pd.DataFrame(rows)


def run(data_dir: Path = OUT_DIR, months: int | None = None) -> dict[str, Any]:
    REPLAY_DIR.mkdir(parents=True, exist_ok=True)
    apps = load_applications(data_dir)
    live = apps[apps["split"] == "live"]
    if months is not None:
        live = live[live["live_month_index"] < months]
    records = load_source_records(data_dir)
    truth = load_ground_truth(data_dir)
    model = RiskModel.load(MODEL_PATH)

    if LEDGER_PATH.exists():
        LEDGER_PATH.unlink()
    ledger = AuditLedger(LEDGER_PATH)
    print("Replaying STATIC arm (no learning)...")
    static = run_arm("STATIC", False, live, records, truth, model, None)
    print("Replaying LEARNING arm (GlassBox loop on)...")
    learning = run_arm("LEARNING", True, live, records, truth, model, ledger)

    df = pd.concat([static["decisions"], learning["decisions"]])
    df.to_csv(REPLAY_DIR / "decisions.csv", index=False)
    metrics = cohort_metrics(df)
    metrics.to_csv(REPLAY_DIR / "cohort_metrics.csv", index=False)
    true_rel = provider_true_reliability(live, records, truth)
    terr = {"STATIC": trust_error(static["trust_path"], true_rel),
            "LEARNING": trust_error(learning["trust_path"], true_rel)}
    learning["trust_path"].to_csv(REPLAY_DIR / "trust_path_learning.csv", index=False)
    true_rel.groupby(["month", "provider"])["correct"].mean().unstack().to_csv(REPLAY_DIR / "true_reliability.csv")
    with open(REPLAY_DIR / "attributions.jsonl", "w") as fh:
        for a in learning["attributions"]:
            fh.write(json.dumps(a, default=str) + "\n")

    world = load_world_config()
    summary = summarize(df, metrics, terr, static, learning, world)
    (REPLAY_DIR / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
    from glassbox.learning.report import write_report
    write_report(summary, metrics, terr, learning, true_rel, DOCS)
    summary["ledger"] = ledger.verify_chain()
    export_bundle()
    print(json.dumps({k: summary[k] for k in ("headline", "ledger")}, indent=2, default=str))
    return summary


def reliability_table(decisions: pd.DataFrame, bins: int = 10) -> pd.DataFrame:
    """Reliability diagram data: stated decision confidence vs how often the engine's own call was right."""
    d = decisions.dropna(subset=["automated_correct"]).copy()
    d["bin"] = np.minimum((d["confidence"] * bins).astype(int), bins - 1)
    out = (d.groupby(["arm", "bin"]).agg(n=("confidence", "size"), mean_confidence=("confidence", "mean"),
                                          accuracy=("automated_correct", "mean")).reset_index())
    out["mean_confidence"] = out["mean_confidence"].round(4)
    out["accuracy"] = out["accuracy"].astype(float).round(4)
    return out[out["n"] >= 15]


def export_bundle(src: Path = REPLAY_DIR, dst: Path = DOCS / "replay") -> None:
    """Copy the small replay results the website serves into docs/ (committed with the code)."""
    dst.mkdir(parents=True, exist_ok=True)
    if (src / "decisions.csv").exists():
        reliability_table(pd.read_csv(src / "decisions.csv")).to_csv(dst / "reliability.csv", index=False)
    for name in ("summary.json", "cohort_metrics.csv", "trust_path_learning.csv", "true_reliability.csv"):
        shutil.copyfile(src / name, dst / name)


def summarize(df, metrics, terr, static, learning, world) -> dict[str, Any]:
    shift_from = min(s["from_live_month"] for s in world["regime_shifts"].values())

    def arm_stats(arm: str, after: int = 0) -> dict[str, float]:
        g = df[(df["arm"] == arm) & (df["month"] >= after)]
        ok, conf = g["automated_correct"].astype(float).to_numpy(), g["confidence"].to_numpy()
        hi = g[g["confidence"] >= 0.8]
        credit = g[g["booked_by_engine"]]
        esc = g[g["escalated"]]
        return {
            "decisions": int(len(g)),
            "value_per_1000_apps_lakh": round(g["value"].sum() / len(g) * 1000 / 1e5, 2),
            "loss_on_bad_auto_approvals_lakh": round(
                (credit["bad"] * credit["amount"] * LOSS_GIVEN_BAD).sum() / 1e5, 1),
            "bad_rate_auto_approved": round(float(credit["bad"].mean()), 4),
            "auto_approval_rate": round(len(credit) / len(g), 4),
            "confidence_ece": round(expected_calibration_error(ok, conf), 4),
            "overconfidence_gap": round(float(hi["confidence"].mean() - hi["automated_correct"].mean()), 4),
            "confidence_brier": round(float(np.mean((conf - ok) ** 2)), 4),
            "escalation_rate": round(len(esc) / len(g), 4),
            "escalation_precision": round(float(1 - esc["automated_correct"].mean()), 4) if len(esc) else None,
        }

    after = max(m for m in df["month"].unique() if m <= df["month"].max() - 6) if df["month"].max() >= 12 else 0
    return {
        "headline": {
            "all_months": {"STATIC": arm_stats("STATIC"), "LEARNING": arm_stats("LEARNING")},
            f"after_month_{after}": {"STATIC": arm_stats("STATIC", after), "LEARNING": arm_stats("LEARNING", after)},
            "source_trust_mae_final": {k: float(v["mean_abs_error"].iloc[-1]) for k, v in terr.items()},
        },
        "regime_shifts": world["regime_shifts"],
        "first_shift_month": shift_from,
        "attribution_causes_learning_arm": {k: round(v, 1) for k, v in sorted(
            learning["causes"].items(), key=lambda kv: -kv[1])},
        "final_registry_learning": learning["registry"],
        "segment_shifts_final": learning["segment_history"][-1] if learning["segment_history"] else {},
        "confidence_model": learning["confidence_model"],
        "policy_recommendations": learning["policy_recommendations"],
        "automation_guard_final": learning.get("automation_guard", {}),
    }


if __name__ == "__main__":
    run()
