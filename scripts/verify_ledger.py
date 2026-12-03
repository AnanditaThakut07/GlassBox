#!/usr/bin/env python3
"""Verify a GlassBox audit ledger independently of the GlassBox server and codebase.

Standard library only (signature check uses `cryptography` if it is installed).

    python scripts/verify_ledger.py https://glassbox-api-48ca.onrender.com
    python scripts/verify_ledger.py ledger.ndjson --checkpoint checkpoint.json

It re-hashes every entry (hash = SHA-256(prev_hash + payload)), checks every link, and checks that
the chain ends at the head named in the Ed25519-signed checkpoint. Keep the checkpoints you
download: if a later ledger no longer contains an earlier signed head, history was rewritten.
"""

from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import json
import sys
import urllib.request

GENESIS = "0" * 64


def checkpoint_message(cp: dict) -> bytes:
    return f"glassbox-checkpoint/v1|{cp['entries']}|{cp['head']}|{cp['at']}|{cp['prev_checkpoint']}".encode()


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"Accept-Encoding": "gzip", "User-Agent": "glassbox-verifier"})
    with urllib.request.urlopen(req, timeout=180) as r:
        data = r.read()
        return gzip.decompress(data) if r.headers.get("Content-Encoding") == "gzip" else data


def verify_signature(cp: dict) -> str:
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError:
        return "skipped (pip install cryptography to check it)"
    try:
        Ed25519PublicKey.from_public_bytes(base64.b64decode(cp["public_key"])).verify(
            base64.b64decode(cp["signature"]), checkpoint_message(cp))
        return f"valid (key {cp['key_id']}{', ephemeral' if cp.get('ephemeral_key') else ''})"
    except Exception:
        return "INVALID"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", help="API base URL, or a local .ndjson export")
    ap.add_argument("--checkpoint", help="checkpoint JSON file (default: fetched from the API)")
    a = ap.parse_args()
    if a.source.startswith("http"):
        base = a.source.rstrip("/")
        cp = json.loads(fetch(base + "/audit/checkpoint"))
        lines = fetch(base + "/audit/export").decode().splitlines()
    else:
        lines = open(a.source, encoding="utf-8").read().splitlines()
        cp = json.load(open(a.checkpoint)) if a.checkpoint else None

    prev, n = GENESIS, 0
    for line in lines:
        if not line.strip():
            continue
        e = json.loads(line)
        n += 1
        if e["prev_hash"] != prev:
            print(f"BROKEN at entry #{e['seq']}: does not link to the previous entry")
            return 1
        if hashlib.sha256((prev + e["payload"]).encode()).hexdigest() != e["hash"]:
            print(f"BROKEN at entry #{e['seq']} ({e['entry_type']} {e['ref_id']}): payload was modified")
            return 1
        prev = e["hash"]
    print(f"chain: {n:,} entries re-hashed, every link intact, head {prev[:16]}…")
    if cp:
        print(f"signature on checkpoint: {verify_signature(cp)}")
        ok = cp["entries"] == n and cp["head"] == prev
        print(f"checkpoint ({cp['at']}): {'matches the chain' if ok else 'DOES NOT match the chain'}")
        if not ok:
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
