"""Twilio Conversation Relay adapter for SheetLine Voice.

Message shapes verified against Twilio docs on 29 Dec 2026:
- Incoming "setup":  {type, sessionId, callSid, from, to, customParameters}
- Incoming "prompt": {type: "prompt", voicePrompt: <caller transcript>,
                      lang: <BCP-47>, last: <bool>, turnState?: start|interim|end}
  Only respond when the caller's turn is finished (last == true, or
  turnState == "end"); hold partial/interim prompts.
- Outgoing text:     {type: "text", token: <text>, last: <bool>}
  Send the final token with last=true to close the talk cycle.
- End session:       {type: "end", handoffData: <JSON string>}
  handoffData comes back to the <Connect> action URL handler in TwiML.

Signature validation happens once, at the WebSocket upgrade, in
server.py (see twilio_signature.py) -- this adapter is transport-only
and does no signature handling itself. Confirmed tickets are passed to
an optional ticket_sink (server.py wires it to ticket_log.py).
"""

from __future__ import annotations

import json

from agent import SheetLineAgent

try:  # optional tracing (no-op unless enabled)
    import tracing
except Exception:  # pragma: no cover
    tracing = None


def normalize_incoming(payload: dict) -> dict:
    """Translate a raw Conversation Relay message into a simple event."""
    kind = payload.get("type", "")
    if kind == "setup":
        return {
            "kind": "setup",
            "session_id": payload.get("sessionId"),
            "call_sid": payload.get("callSid"),
            "from": payload.get("from"),
            "to": payload.get("to"),
            "params": payload.get("customParameters") or {},
        }
    if kind == "prompt":
        transcript = (
            payload.get("voicePrompt")
            or payload.get("lastUserText")
            or payload.get("text")
            or ""
        ).strip()
        finished = bool(payload.get("last")) or payload.get("turnState") == "end"
        return {
            "kind": "prompt" if finished else "prompt_partial",
            "transcript": transcript,
            "lang": payload.get("lang"),
            "last": finished,
        }
    return {"kind": "ignore", "raw_type": kind}


def text_message(text: str, lang: str | None = None) -> dict:
    msg: dict = {"type": "text", "token": text, "last": True}
    if lang:
        msg["lang"] = lang
    return msg


def end_message(handoff: dict) -> dict:
    return {"type": "end", "handoffData": json.dumps(handoff)}


class RelaySession:
    """One phone call: Conversation Relay messages in, messages out."""

    def __init__(self, agent: SheetLineAgent | None = None, ticket_sink=None):
        self.agent = agent or SheetLineAgent()
        self.ticket_sink = ticket_sink
        self.setup: dict = {}

    def _emit_ticket(self, ticket) -> None:
        if ticket is None or self.ticket_sink is None:
            return
        try:
            self.ticket_sink(ticket, dict(self.setup))
        except Exception as exc:  # logging must never break a live call
            print(f"[relay] ticket sink failed: {exc!r}", flush=True)

    def _trace_key(self) -> str:
        return str(self.setup.get("session_id") or self.setup.get("call_sid") or id(self))

    def close(self, reason: str = "connection_closed") -> None:
        """End the call-level trace span (called by server.py on disconnect)."""
        if tracing is not None and self.setup:
            tracing.end_call(self._trace_key(), **{"sheetline.call.end_reason": reason})

    def handle(self, payload: dict) -> list[dict]:
        event = normalize_incoming(payload)
        if event["kind"] == "setup":
            self.setup = event
            if tracing is not None:
                # Only the session/call ids; never the caller's phone number.
                tracing.start_call(
                    self._trace_key(),
                    **{
                        "sheetline.transport": "twilio_conversation_relay",
                        "sheetline.session_id": event.get("session_id") or "",
                        "sheetline.call_sid": event.get("call_sid") or "",
                    },
                )
            return [text_message(self.agent.greeting())]
        if event["kind"] == "prompt_partial":
            return []  # caller is still speaking; hold the reply
        if event["kind"] == "prompt":
            reply = self.agent.respond(event["transcript"])
            self._emit_ticket(reply.ticket)
            if reply.action == "handoff":
                self.close("handoff")
            out = [text_message(reply.text, lang=event.get("lang"))]
            if reply.action == "handoff":
                out.append(end_message({
                    "reasonCode": "live-agent-handoff",
                    "reason": "Caller asked for a person",
                    "partialTicket": reply.ticket,
                }))
            return out
        return []
