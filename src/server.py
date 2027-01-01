"""Live Twilio Conversation Relay WebSocket server.

Run (after `pip install -r requirements.txt` and exposing this server over a
public HTTPS/WSS URL, e.g. a tunnel or your host's endpoint):

    PORT=8080 TWILIO_AUTH_TOKEN=... TWILIO_PUBLIC_WS_URL=wss://YOUR_HOST/relay \
        python3 src/server.py

Then point the number's voice webhook at TwiML like:

    <Response><Connect>
      <ConversationRelay url="wss://YOUR_PUBLIC_HOST/relay"
                         turnDetection="true" />
    </Connect></Response>

Security: when TWILIO_AUTH_TOKEN is set (required for any real call),
every WebSocket upgrade must carry a valid X-Twilio-Signature for the
request URL -- invalid or missing signatures are rejected before any
prompt is trusted (see twilio_signature.py). Without a token the server
still runs for local testing with a loud warning; set
REQUIRE_TWILIO_SIGNATURE=1 to fail closed instead.

Tickets: confirmed tickets and handoff partials are appended as JSON
lines to TICKET_LOG_PATH (default: tickets.jsonl in the working
directory -- keep it out of the public repo, see .gitignore).

On "end" messages (handoff), your <Connect> action URL receives
handoffData - use it to dial the human number. No number is hard-coded.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from relay_adapter import RelaySession  # noqa: E402
from ticket_log import append_ticket  # noqa: E402
from twilio_signature import validate_any  # noqa: E402


def _get_header(headers, name: str) -> str:
    if headers is None:
        return ""
    try:
        value = headers.get(name)  # headers objects are case-insensitive
    except Exception:
        value = None
    if value:
        return str(value)
    try:
        items = headers.items()
    except Exception:
        return ""
    lowered = name.lower()
    for key, val in items:
        if str(key).lower() == lowered:
            return str(val)
    return ""


def _request_parts(websocket) -> tuple[dict, str]:
    """(headers, path) for both websockets>=12 (websocket.request) and legacy."""
    request = getattr(websocket, "request", None)
    if request is not None:
        headers = getattr(request, "headers", {}) or {}
        path = getattr(request, "path", "") or getattr(request, "resource", "") or ""
        return headers, str(path)
    headers = getattr(websocket, "request_headers", {}) or {}
    return headers, str(getattr(websocket, "path", "") or "")


def candidate_urls(websocket, env: dict | None = None) -> list[str]:
    """URLs Twilio may have signed for this upgrade, most specific first."""
    env = os.environ if env is None else env
    urls: list[str] = []

    def add(url: str) -> None:
        url = (url or "").strip()
        if url and url not in urls:
            urls.append(url)

    add(env.get("TWILIO_PUBLIC_WS_URL", ""))
    headers, path = _request_parts(websocket)
    if not path.startswith("/"):
        path = "/" + path if path else "/relay"
    host = _get_header(headers, "Host") or env.get("TWILIO_PUBLIC_HOST", "")
    if host:
        forwarded = _get_header(headers, "X-Forwarded-Proto").lower()
        schemes = []
        if forwarded in ("https", "wss"):
            schemes.append(forwarded)
        for scheme in ("wss", "https", "ws", "http"):
            if scheme not in schemes:
                schemes.append(scheme)
        for scheme in schemes:
            add(f"{scheme}://{host}{path}")
    return urls


def signature_ok(websocket, env: dict | None = None) -> bool:
    """Enforce X-Twilio-Signature when a token is configured.

    Token set            -> signature required and must be valid.
    Token unset + REQUIRE_TWILIO_SIGNATURE=1 -> fail closed.
    Token unset otherwise -> local unsigned mode (loud warning in main()).
    """
    env = os.environ if env is None else env
    token = (env.get("TWILIO_AUTH_TOKEN") or "").strip()
    if not token:
        return not _truthy(env.get("REQUIRE_TWILIO_SIGNATURE"))
    headers, _path = _request_parts(websocket)
    signature = _get_header(headers, "X-Twilio-Signature")
    if not signature:
        return False
    return validate_any(token, candidate_urls(websocket, env), signature)


def _truthy(value) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def _ticket_sink():
    path = os.environ.get("TICKET_LOG_PATH", "tickets.jsonl")
    return lambda ticket, meta=None: append_ticket(path, ticket, meta)


async def handler(websocket) -> None:
    if not signature_ok(websocket):
        print("[relay] rejected unsigned/invalid Twilio upgrade", flush=True)
        await websocket.close(code=1008, reason="Invalid Twilio signature")
        return
    session = RelaySession(ticket_sink=_ticket_sink())
    print("[relay] connected", flush=True)
    try:
        async for raw in websocket:
            try:
                payload = json.loads(raw)
            except (TypeError, ValueError):
                continue
            for msg in session.handle(payload):
                if msg.get("type") == "end":
                    print(f"[relay] handoff: {msg.get('handoffData', '')}", flush=True)
                await websocket.send(json.dumps(msg))
    except Exception as exc:  # connection dropped etc.
        print(f"[relay] closed: {exc!r}", flush=True)
    finally:
        session.close()


async def main() -> None:
    import websockets

    port = int(os.environ.get("PORT", "8080"))
    if not (os.environ.get("TWILIO_AUTH_TOKEN") or "").strip():
        print(
            "[relay] WARNING: TWILIO_AUTH_TOKEN not set - "
            "signature validation OFF (local testing only)",
            flush=True,
        )
    async with websockets.serve(handler, "0.0.0.0", port):
        print(f"[relay] SheetLine Voice listening on port {port}", flush=True)
        await asyncio.Future()  # run forever


if __name__ == "__main__":
    asyncio.run(main())
