"""Signed checkpoints of the audit ledger.

A hash chain proves that no entry was edited *relative to the head*. Whoever
controls the database could still rebuild the whole chain from scratch, so the
head itself must be pinned somewhere outside the server:

* every checkpoint (entry count + head hash + time) is signed with Ed25519, and
  each one names the previous checkpoint, so checkpoints form their own chain;
* anyone may keep the checkpoints they have seen (the website's verifier keeps
  them in the visitor's browser). A later ledger that does not still contain an
  earlier signed head is proof the history was rewritten.

The signing key comes from ``GLASSBOX_SIGNING_SECRET`` (any string; the Render
Blueprint generates one). Without it an ephemeral key is used and the
checkpoint says so.
"""

from __future__ import annotations

import base64
import hashlib
import os
from datetime import datetime, timezone
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

ALG = "Ed25519"


def checkpoint_message(cp: dict[str, Any]) -> bytes:
    """The exact bytes that are signed (also rebuilt by the browser verifier and scripts/verify_ledger.py)."""
    return (f"glassbox-checkpoint/v1|{cp['entries']}|{cp['head']}|{cp['at']}|{cp['prev_checkpoint']}").encode()


class CheckpointSigner:
    def __init__(self, secret: str | None = None):
        secret = secret if secret is not None else os.environ.get("GLASSBOX_SIGNING_SECRET")
        self.ephemeral = not secret
        seed = hashlib.sha256(secret.encode()).digest() if secret else os.urandom(32)
        self._key = Ed25519PrivateKey.from_private_bytes(seed)
        raw = self._key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self.public_key = base64.b64encode(raw).decode()
        self.key_id = hashlib.sha256(raw).hexdigest()[:16]
        self.log: list[dict[str, Any]] = []

    def checkpoint(self, verify: dict[str, Any]) -> dict[str, Any]:
        """Sign the current head (re-uses the last checkpoint if nothing was appended since)."""
        if not verify.get("valid"):
            raise ValueError("refusing to sign a ledger that does not verify")
        if self.log and self.log[-1]["entries"] == verify["entries"] and self.log[-1]["head"] == verify["head"]:
            return self.log[-1]
        prev = self.log[-1]["digest"] if self.log else "0" * 64
        cp = {"entries": verify["entries"], "head": verify["head"],
              "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "prev_checkpoint": prev}
        msg = checkpoint_message(cp)
        cp.update(alg=ALG, key_id=self.key_id, public_key=self.public_key, ephemeral_key=self.ephemeral,
                  signature=base64.b64encode(self._key.sign(msg)).decode(),
                  digest=hashlib.sha256(msg).hexdigest(), message=msg.decode())
        self.log.append(cp)
        del self.log[:-500]
        return cp


def verify_checkpoint(cp: dict[str, Any]) -> bool:
    try:
        pk = Ed25519PublicKey.from_public_bytes(base64.b64decode(cp["public_key"]))
        pk.verify(base64.b64decode(cp["signature"]), checkpoint_message(cp))
        return True
    except Exception:
        return False
