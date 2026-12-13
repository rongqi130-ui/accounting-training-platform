"""Canonical digests for the K0 template and the data read for one report."""

import hashlib
import json

ENGINE_VERSION = "1.2.0"
CHECKS_VERSION = "1.2.0"


def canonical_digest(value):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                         allow_nan=False).encode("utf-8")
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


def build_state_digest(*, template, book_id, period, accounts, opening, vouchers,
                       annual_evidence, flags, engine_version=ENGINE_VERSION,
                       checks_version=CHECKS_VERSION):
    """Hash the same normalized inputs used by the state, without touching storage."""
    return canonical_digest({
        "engine_version": engine_version,
        "checks_version": checks_version,
        "template": {"id": template.meta["template_id"], "version": template.meta["version"],
                     "digest": template.digest},
        "book_id": book_id,
        "period": period,
        "accounts": accounts,
        "opening": opening,
        "vouchers": vouchers,
        "annual_evidence": annual_evidence,
        "flags": flags,
    })
