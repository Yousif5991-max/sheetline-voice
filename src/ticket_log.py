"""Append-only JSONL ticket log for live calls.

Each confirmed ticket (and each handoff partial) is written as one JSON
line so a shop can follow up after the call ends instead of relying on
the server console. No secrets belong in a ticket; caller details are
only what the caller said on the call.
"""

from __future__ import annotations

import json
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path

try:  # optional tracing (no-op unless enabled)
    import tracing
except Exception:  # pragma: no cover
    tracing = None

_RELAY_KEYS = ("session_id", "call_sid", "from", "to")


def append_ticket(path: str | Path, ticket: dict, meta: dict | None = None) -> dict:
    record: dict = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "ticket": ticket,
    }
    if meta:
        relay = {k: meta[k] for k in _RELAY_KEYS if meta.get(k)}
        if relay:
            record["relay"] = relay
    span = nullcontext(None)
    if tracing is not None:
        try:
            if tracing.enabled():
                span = tracing.span("sheetline.ticket_write", "TOOL")
        except Exception:
            span = nullcontext(None)
    with span as sp:
        record = _append(path, record)
        if sp is not None:
            sp.set(**{
                "sheetline.ticket.stage": "appended_to_log",
                "sheetline.ticket.type": ticket.get("type"),
                "sheetline.ticket.ref": ticket.get("ref"),
            })
    return record


def _append(path: str | Path, record: dict) -> dict:
    target = Path(path)
    if target.parent and str(target.parent) not in ("", "."):
        target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record
