# SheetLine Voice — Twilio Voice AI Hackathon entry draft

**Track 1: The Voice AI Agent.** A phone intake agent for sheet-metal
fabrication shops. A caller phones in a quote request or a quality problem;
the agent runs a structured conversation, reads back a summary for
confirmation, and logs a ticket. No price is ever quoted on the call — an
engineer confirms pricing.

Built for the [Twilio Voice AI Hackathon](https://twilio.devpost.com/)
(Devpost). Deadline: **25 Jan 2027, 5:00 pm Pacific Time**
(= 26 Jan 2027, 03:00 Cairo time).

## What it does

- **Quote intake** — collects part, material, thickness, quantity, size,
  operations (laser cutting, bending, punching, welding, powder coating),
  due date and delivery/pickup, one question at a time.
- **Confirmation before logging** — reads the summary back; "change the
  thickness" style corrections are handled; a ticket exists only after "yes".
- **Quality intake** — defect/damage/delay reports switch to a QC flow and
  produce a ticket with an 8D starter (owner + problem + containment) for the
  quality team. No outcome is promised on the call.
- **Human handoff** — "talk to a person" ends the Relay session with a
  `handoffData` payload carrying the partial ticket to the TwiML action URL.

## Architecture

```
Caller phone ──voice──▶ Twilio number ──ConversationRelay (WSS)──▶ src/server.py
                                                                      │
                                            src/relay_adapter.py ◀──┤  setup / prompt / text / end
                                                                      ▼
                                                              src/agent.py
                                                       (slot extraction + flow)
                                                                      │
                                                              ticket JSON (logged)
```

See `diagrams/architecture.svg`. Demo: `python3 src/simulator.py --demo`.

## Run it locally (no Twilio needed yet)

```bash
python3 src/simulator.py            # interactive caller simulator
python3 src/simulator.py --demo     # scripted quote-request call
python3 src/simulator.py --demo-quality
python3 -m unittest discover -s tests -v
```

Python 3.10+, standard library only for the core, simulator and tests.

## Go live on Twilio (owner steps — not done in this draft)

1. Create a Twilio account (free trial, no credit card; 30-day trial,
   75 voice minutes). Conversation Relay is **not** available on trial
   accounts — request the hackathon's free $25 promo code by
   **22 Jan 2027, 12:00 pm PT** (first-come, while supplies last), or ask
   before upgrading to a paid account. No payment is made without the
   owner's explicit approval.
2. Get a phone number (judges must be able to dial it).
3. Host `src/server.py` behind a public WSS URL (a `Dockerfile` is
   included; hosting account needs owner approval first):
   `PORT=8080 TWILIO_AUTH_TOKEN=... TWILIO_PUBLIC_WS_URL=wss://YOUR_HOST/relay python3 src/server.py`
   (needs `pip install -r requirements.txt`; env names are in `.env.example`).
4. Point the number's voice webhook at TwiML:
   `<Connect><ConversationRelay url="wss://YOUR_HOST/relay" turnDetection="true"/></Connect>`
5. **Signature validation is enforced in `src/server.py`** when
   `TWILIO_AUTH_TOKEN` is set: upgrades without a valid
   `X-Twilio-Signature` for the request URL are rejected (1008) before
   any prompt is trusted (`src/twilio_signature.py`, stdlib mirror of
   Twilio's RequestValidator algorithm; covered by tests, including a
   live local WebSocket upgrade test). Set the token env var before
   real calls; leave it unset only for local testing (loud warning).
6. Wire the `<Connect>` action URL to receive `handoffData` and dial the
   human number. No number is hard-coded in this draft.

## Submission requirements this draft is built to meet

- Public open-source GitHub repo with a license file (`LICENSE`, MIT).
- Text description — see `SUBMISSION.md` for the ready-to-review draft.
- Demo video under 3 minutes on public YouTube (script in `SUBMISSION.md`).
- The Twilio phone number to dial is included in the final submission
  (placeholder until the owner creates the account/number).
- Project must stay free for judges to test until judging ends
  (judging 4–16 Feb 2027; winners announced 19 Feb 2027).

## Honest limitations

- **Not yet tested against a live Twilio call** — no Twilio account exists
  yet. Conversation Relay message shapes were verified against current
  Twilio docs; the live audio path (latency, turn detection, barge-in) is
  still to be proven on a real call.
- Slot extraction is deterministic regex/keyword based (no LLM call in the
  core). An LLM orchestrator can be plugged in behind
  `SheetLineAgent.respond()` later; the hackathon allows bringing your own LLM.
- Tickets are appended to a JSONL log (`TICKET_LOG_PATH`, default
  `tickets.jsonl`, git-ignored) by the live server. A real shop deployment
  still needs a proper database and caller-data handling review; the
  JSONL log is single-instance only.
- English-first prompts. Relay `lang` is passed through per reply; Arabic
  voice quality is untested and not claimed.
