"""Seed the live website: a realistic decision history, learned state and demo cases.

Walks the first live months like the replay does (decide -> outcomes arrive
months later -> learning update at month end), on a sample of applications,
using the same service the website runs. Writes to artifacts/site/:

* ledger.db              hash-chained audit trail (traces, outcomes, learning)
* learning_state.joblib  learned trust / confidence / segment overlay
* demo_cases.json        hand-picked traces that show each behaviour

Run: make seed
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import joblib
import pandas as pd

from glassbox.api.service import SITE_DIR, GlassBoxService
from glassbox.trace.store import AuditLedger

PER_MONTH = 110
MONTHS = 14


def seed(site_dir: Path = SITE_DIR, per_month: int = PER_MONTH, months: int = MONTHS) -> dict:
    site_dir.mkdir(parents=True, exist_ok=True)
    for f in ("ledger.db", "learning_state.joblib", "demo_cases.json"):
        (site_dir / f).unlink(missing_ok=True)
    svc = GlassBoxService.from_artifacts(site_dir / "ledger.db", load_state=False)
    live = svc.apps[(svc.apps["split"] == "live") & (svc.apps["live_month_index"] < months)]
    pending, t0 = [], time.time()
    for m in sorted(live["live_month_index"].unique()):
        cohort = live[live["live_month_index"] == m].sample(per_month, random_state=int(m)) \
            .sort_values("application_date")
        for a in cohort["application_id"]:
            tr = svc.decide(a)
            out = svc.simulator.observe(tr)
            pending.append((out.observed_at, tr, out))
        month_end = (pd.Timestamp(cohort["application_date"].min()) + pd.offsets.MonthEnd(0)).strftime("%Y-%m-%d")
        arrived = [p for p in pending if p[0] <= month_end]
        pending = [p for p in pending if p[0] > month_end]
        for _, tr, out in arrived:
            app, recs = svc.inputs_for(tr.application_id)
            svc.loop.process_outcome(app, recs, tr, out)
        svc.learning_update(month_end)
        print(f"  month {m:2d}: {len(cohort)} decided, {len(arrived)} outcomes in ({time.time() - t0:.0f}s)",
              flush=True)
    joblib.dump(svc.loop.state(), site_dir / "learning_state.joblib")
    cases = pick_demo_cases(svc.ledger)
    (site_dir / "demo_cases.json").write_text(json.dumps(cases, indent=2))
    result = {"ledger": svc.verify(), "demo_cases": len(cases), "awaiting_outcome": len(pending)}
    print(json.dumps(result, indent=2))
    return result


CASES = [
    ("clean_approve", "Clean approval", "Every source agrees, nothing missing: the engine approves on its own."),
    ("conditional", "Conditional approval", "Approved, but only once a named gap is closed before disbursal."),
    ("policy_reject", "Policy decline", "A hard credit-policy rule fails; the trace shows which and by how much."),
    ("conflict_escalation", "Conflicting evidence", "Sources disagree on a key fact, so the engine refers the "
                                                    "file to a human instead of guessing."),
    ("insufficient_evidence", "Missing evidence that matters", "A document is missing and the engine shows it "
                                                               "could flip the verdict, so it asks for it."),
    ("source_error", "Caught out by a lying source", "The engine approved on a document that turned out to be "
                                                     "wrong; attribution blames that source and its trust drops."),
    ("false_approve", "A mistake, audited", "The engine approved, the loan went bad, and error attribution "
                                            "explains what should have been done differently."),
    ("escalation_saved", "Escalation that paid off", "The engine would have approved a loan that went bad; "
                                                     "escalating to a human caught it."),
    ("false_reject", "Too strict?", "Declined, yet the applicant repaid elsewhere: evidence that a rule may be "
                                    "too tight."),
]


def pick_demo_cases(ledger: AuditLedger) -> list[dict]:
    outcomes = {e["ref_id"]: e["payload"] for e in ledger.iter_entries("OUTCOME")}
    found: dict[str, dict] = {}
    for e in ledger.iter_entries("TRACE"):
        t = e["payload"]
        d, v = t["decision"], t["decision"]["verdict"]
        o = outcomes.get(t["trace_id"])
        cls = (o or {}).get("comparison", {}).get("outcome_class")
        attributed = bool((o or {}).get("attribution"))
        blamed = {b["cause"] for b in ((o or {}).get("attribution") or {}).get("blame", [])}
        checks = {
            "clean_approve": v == "APPROVE" and not t["conflicts"] and not t["missing_information"]
            and d["decision_confidence"] > 0.9,
            "conditional": v == "CONDITIONAL_APPROVE" and bool(d["conditions"]),
            "policy_reject": v == "REJECT" and any(p["result"] == "FAIL" and p["effect"] == "REJECT"
                                                   for p in t["policy_evaluations"]),
            "conflict_escalation": v == "ESCALATE_TO_HUMAN" and any(c["kind"] == "SOURCE_DISAGREEMENT"
                                                                    for c in t["conflicts"]),
            "insufficient_evidence": v == "INSUFFICIENT_EVIDENCE" and any(m.get("could_flip_decision")
                                                                          for m in t["missing_information"]),
            "source_error": cls in ("FALSE_APPROVE", "HUMAN_MISS") and bool(blamed & {"SOURCE_ERROR",
                                                                                      "CONFLICT_MISRESOLVED"}),
            "false_approve": cls == "FALSE_APPROVE" and bool(blamed - {"IRREDUCIBLE_RISK"}),
            "escalation_saved": cls == "ESCALATION_SAVED",
            "false_reject": cls == "FALSE_REJECT" and "POLICY_TOO_STRICT" in blamed,
        }
        for key, ok in checks.items():
            if ok and key not in found:
                found[key] = {"trace_id": t["trace_id"], "application_id": t["application_id"]}
    return [{"key": k, "title": title, "description": desc, **found[k]} for k, title, desc in CASES if k in found]


if __name__ == "__main__":
    seed()
