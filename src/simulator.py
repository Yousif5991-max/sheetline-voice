"""Local text simulator - exercises the agent exactly as a caller would.

Usage:
    python3 src/simulator.py            # interactive, type caller lines
    python3 src/simulator.py --demo     # scripted happy-path quote request
    python3 src/simulator.py --demo-quality

No Twilio account, number, or credentials needed. This is the offline demo
used to rehearse the call flow and the 3-minute demo video script.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent import SheetLineAgent  # noqa: E402

try:  # optional tracing (no-op unless enabled)
    import tracing  # noqa: E402
except Exception:  # pragma: no cover
    tracing = None

DEMO_QUOTE = [
    "I need a quote request please",
    "A mounting bracket, mild steel, 3 mm thick, 50 pieces, 600 by 400, laser cutting and bending, needed by next Friday, delivery",
    "Yes that's all correct, please log it",
]

DEMO_QUALITY = [
    "There's a quality issue with my last delivery",
    "Batch B-118, the brackets arrived damaged with scratches",
    "Yesterday morning when we opened the crate",
    "Call me back on this number",
]


def run(lines: list[str] | None = None) -> SheetLineAgent:
    if tracing is not None and tracing.enabled():
        tracing.start_call("simulator", **{"sheetline.transport": "simulator"})
        print(f"[tracing] {tracing.mode()}", file=sys.stderr)
    try:
        return _run(lines)
    finally:
        if tracing is not None:
            tracing.end_call("simulator")


def _run(lines: list[str] | None = None) -> SheetLineAgent:
    agent = SheetLineAgent()
    print(f"AGENT: {agent.greeting()}")
    if lines is None:
        lines = (line.rstrip("\n") for line in sys.stdin)
    for line in lines:
        if not line.strip():
            continue
        print(f"CALLER: {line.strip()}")
        reply = agent.respond(line)
        print(f"AGENT: {reply.text}")
        if reply.ticket:
            print(f"TICKET: {json.dumps(reply.ticket, indent=2)}")
        if reply.action == "handoff":
            print("[handoff to a person]")
            break
    return agent


if __name__ == "__main__":
    if "--demo-quality" in sys.argv:
        run(DEMO_QUALITY)
    elif "--demo" in sys.argv:
        run(DEMO_QUOTE)
    else:
        run()
