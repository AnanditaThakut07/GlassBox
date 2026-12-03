"""Append-only, hash-chained audit ledger (the "TrustChain").

Every entry — a decision trace, a post-decision outcome, a learning update —
is stored with ``hash = SHA-256(prev_hash || canonical_json(payload))``.
Editing or deleting any past entry breaks every hash after it, which
:meth:`AuditLedger.verify_chain` detects. Outcomes never overwrite a trace;
they are appended and linked to it by ``trace_id``.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from glassbox.trace.schema import DecisionTrace

GENESIS = "0" * 64

SCHEMA = """
CREATE TABLE IF NOT EXISTS ledger (
    seq          INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_type   TEXT NOT NULL,          -- TRACE | OUTCOME | LEARNING
    ref_id       TEXT NOT NULL,          -- trace_id (TRACE/OUTCOME) or update id
    application_id TEXT,
    recorded_at  TEXT NOT NULL,
    payload      TEXT NOT NULL,
    prev_hash    TEXT NOT NULL,
    hash         TEXT NOT NULL UNIQUE
);
CREATE INDEX IF NOT EXISTS idx_ledger_ref ON ledger(ref_id);
CREATE INDEX IF NOT EXISTS idx_ledger_app ON ledger(application_id);
CREATE INDEX IF NOT EXISTS idx_ledger_type ON ledger(entry_type);
"""


def canonical(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str, ensure_ascii=False)


def chain_hash(prev_hash: str, payload_json: str) -> str:
    return hashlib.sha256((prev_hash + payload_json).encode()).hexdigest()


class AuditLedger:
    def __init__(self, path: str | Path = ":memory:"):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.executescript(SCHEMA)

    # ---------------------------------------------------------------- writing
    def _head(self) -> str:
        row = self.conn.execute("SELECT hash FROM ledger ORDER BY seq DESC LIMIT 1").fetchone()
        return row[0] if row else GENESIS

    def append(self, entry_type: str, ref_id: str, payload: dict[str, Any],
               application_id: str | None = None, recorded_at: str | None = None) -> str:
        body = canonical(payload)
        prev = self._head()
        h = chain_hash(prev, body)
        self.conn.execute(
            "INSERT INTO ledger(entry_type, ref_id, application_id, recorded_at, payload, prev_hash, hash) "
            "VALUES (?,?,?,?,?,?,?)",
            (entry_type, ref_id, application_id,
             recorded_at or datetime.now(timezone.utc).isoformat(timespec="seconds"), body, prev, h))
        self.conn.commit()
        return h

    def record_trace(self, trace: DecisionTrace) -> str:
        return self.append("TRACE", trace.trace_id, trace.model_dump(mode="json"),
                           trace.application_id, trace.decided_at)

    def record_outcome(self, trace_id: str, outcome: dict[str, Any], application_id: str | None = None,
                       recorded_at: str | None = None) -> str:
        return self.append("OUTCOME", trace_id, outcome, application_id, recorded_at)

    def record_learning(self, update_id: str, payload: dict[str, Any], recorded_at: str | None = None) -> str:
        return self.append("LEARNING", update_id, payload, None, recorded_at)

    # ---------------------------------------------------------------- reading
    def get_trace(self, trace_id: str, with_outcome: bool = True) -> DecisionTrace | None:
        row = self.conn.execute("SELECT payload FROM ledger WHERE entry_type='TRACE' AND ref_id=?",
                                (trace_id,)).fetchone()
        if not row:
            return None
        trace = DecisionTrace.model_validate_json(row[0])
        if with_outcome:
            out = self.get_outcome(trace_id)
            if out:
                trace.post_decision_outcome = out
        return trace

    def get_outcome(self, trace_id: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT payload FROM ledger WHERE entry_type='OUTCOME' AND ref_id=? "
                                "ORDER BY seq DESC LIMIT 1", (trace_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def latest_trace_for(self, application_id: str) -> DecisionTrace | None:
        row = self.conn.execute("SELECT ref_id FROM ledger WHERE entry_type='TRACE' AND application_id=? "
                                "ORDER BY seq DESC LIMIT 1", (application_id,)).fetchone()
        return self.get_trace(row[0]) if row else None

    def iter_entries(self, entry_type: str | None = None) -> Iterator[dict[str, Any]]:
        q = "SELECT seq, entry_type, ref_id, application_id, recorded_at, payload, prev_hash, hash FROM ledger"
        args: tuple = ()
        if entry_type:
            q += " WHERE entry_type=?"
            args = (entry_type,)
        for seq, et, ref, app, at, payload, prev, h in self.conn.execute(q + " ORDER BY seq", args):
            yield {"seq": seq, "entry_type": et, "ref_id": ref, "application_id": app, "recorded_at": at,
                   "payload": json.loads(payload), "prev_hash": prev, "hash": h}

    def headers(self, entry_type: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        """Most recent chain entries without payloads (newest last)."""
        q = "SELECT seq, entry_type, ref_id, application_id, recorded_at, prev_hash, hash FROM ledger"
        args: tuple = ()
        if entry_type:
            q += " WHERE entry_type=?"
            args = (entry_type,)
        rows = self.conn.execute(q + " ORDER BY seq DESC LIMIT ?", (*args, limit)).fetchall()
        keys = ("seq", "entry_type", "ref_id", "application_id", "recorded_at", "prev_hash", "hash")
        return [dict(zip(keys, r)) for r in reversed(rows)]

    def list_traces(self, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT seq, ref_id, application_id, recorded_at, json_extract(payload,'$.decision.verdict'), "
            "json_extract(payload,'$.decision.decision_confidence'), json_extract(payload,'$.uncertainty.risk') "
            "FROM ledger WHERE entry_type='TRACE' ORDER BY seq DESC LIMIT ? OFFSET ?", (limit, offset)).fetchall()
        return [{"seq": s, "trace_id": t, "application_id": a, "decided_at": d, "verdict": v,
                 "decision_confidence": c, "risk": r} for s, t, a, d, v, c, r in rows]

    def decision_field(self) -> list[tuple]:
        """Every decision with its latest outcome, in a compact form for the website's ledger view:
        (trace_id, verdict, risk, decision_confidence, outcome_class, first blamed cause)."""
        return self.conn.execute(
            "SELECT t.ref_id, json_extract(t.payload,'$.decision.verdict'), json_extract(t.payload,'$.uncertainty.risk'), "
            "json_extract(t.payload,'$.decision.decision_confidence'), "
            "json_extract(o.payload,'$.comparison.outcome_class'), json_extract(o.payload,'$.attribution.blame[0].cause') "
            "FROM ledger t LEFT JOIN ledger o ON o.seq = (SELECT MAX(seq) FROM ledger WHERE entry_type='OUTCOME' "
            "AND ref_id=t.ref_id) WHERE t.entry_type='TRACE' ORDER BY t.seq").fetchall()

    def count(self, entry_type: str | None = None) -> int:
        if entry_type:
            return self.conn.execute("SELECT COUNT(*) FROM ledger WHERE entry_type=?", (entry_type,)).fetchone()[0]
        return self.conn.execute("SELECT COUNT(*) FROM ledger").fetchone()[0]

    def export_batch(self, after_seq: int, upto_seq: int, n: int = 200) -> list[str]:
        """Raw ledger rows as JSON lines (payload is the exact canonical text that was hashed)."""
        out = []
        for seq, et, ref, app, at, payload, prev, h in self.conn.execute(
                "SELECT seq, entry_type, ref_id, application_id, recorded_at, payload, prev_hash, hash "
                "FROM ledger WHERE seq > ? AND seq <= ? ORDER BY seq LIMIT ?", (after_seq, upto_seq, n)).fetchall():
            out.append(json.dumps({"seq": seq, "entry_type": et, "ref_id": ref, "application_id": app,
                              "recorded_at": at, "prev_hash": prev, "hash": h, "payload": payload},
                             ensure_ascii=False) + "\n")
        return out

    def max_seq(self) -> int:
        return self.conn.execute("SELECT COALESCE(MAX(seq), 0) FROM ledger").fetchone()[0]

    def entries_for(self, ref_id: str) -> list[dict[str, Any]]:
        """Raw ledger rows for one trace (its TRACE entry and any OUTCOME entries), payload as hashed text."""
        rows = self.conn.execute("SELECT seq, entry_type, ref_id, recorded_at, payload, prev_hash, hash FROM ledger "
                                 "WHERE ref_id=? ORDER BY seq", (ref_id,)).fetchall()
        keys = ("seq", "entry_type", "ref_id", "recorded_at", "payload", "prev_hash", "hash")
        return [dict(zip(keys, r)) for r in rows]

    # ------------------------------------------------------------- integrity
    def verify_chain(self) -> dict[str, Any]:
        prev = GENESIS
        n = 0
        for seq, payload, prev_hash, h in self.conn.execute(
                "SELECT seq, payload, prev_hash, hash FROM ledger ORDER BY seq"):
            n += 1
            if prev_hash != prev:
                return {"valid": False, "entries": n, "broken_at_seq": seq, "reason": "prev_hash does not link"}
            if chain_hash(prev, payload) != h:
                return {"valid": False, "entries": n, "broken_at_seq": seq, "reason": "payload was modified"}
            prev = h
        return {"valid": True, "entries": n, "head": prev}

    def close(self) -> None:
        self.conn.close()
