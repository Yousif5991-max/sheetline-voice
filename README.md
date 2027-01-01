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

## Future AGI: tracing and evals

SheetLine Voice is also entered in Future AGI Hacks (theme: "AI agents
hallucinate. Build ones that don't."). This section covers how the agent is
observed (tracing) and evaluated (evals) with Future AGI tooling. Both are
optional: the core, simulator, tests and deterministic eval checks still run
on the Python standard library with no keys.

### Why it avoids hallucinating

- The conversation core is deterministic (regex/keyword slot extraction plus
  a flow state machine in `src/agent.py`). There is no LLM call, so there is
  no generated text that could invent a value.
- A quote ticket is created only after the agent reads the summary back and
  the caller says an explicit "yes".
- The agent never states a price or lead time; an engineer confirms both.
  A price or lead-time question at read-back gets a refusal and the summary
  again.
- Every ticket field is copied from the caller's own words (checked by the
  `ticket_fields_traceable` eval).

### Tracing (Future AGI Observe / traceAI)

`src/tracing.py` adds manual OpenTelemetry spans through
`fi-instrumentation-otel` (`register(project_name="sheetline-voice",
project_type=ProjectType.OBSERVE)`):

```
sheetline.call                  one phone call (Relay session) or simulator run
  sheetline.turn                one caller utterance -> one agent reply
    sheetline.slot_extraction   which slots changed on this turn
    sheetline.confirmation      yes / no / correction / price question at read-back
    sheetline.state_transition  mode or confirmation-state changes
    sheetline.ticket_write      ticket created, and appended to the JSONL log
    sheetline.handoff           caller asked for a person
```

Enable export to Future AGI:

```bash
pip install -r requirements-tracing.txt
cp .env.example .env            # then put FI_API_KEY and FI_SECRET_KEY in .env
export SHEETLINE_TRACING=1
python3 src/simulator.py --demo
```

`.env` is read automatically (existing environment variables win) and is
git-ignored. If `SHEETLINE_TRACING` is unset, the FI keys are missing, or
`fi-instrumentation-otel` is not installed, tracing is a no-op.

Local trace file without an account (still needs the tracing packages):

```bash
SHEETLINE_TRACE_FILE=evals/trace_demo.jsonl SHEETLINE_TRACE_CONTENT=1 python3 src/simulator.py --demo
```

Privacy: caller and agent text and slot values are left out of spans by
default (only lengths and slot names are recorded). `SHEETLINE_TRACE_CONTENT=1`
adds the text, which is fine for the scripted demo calls. Caller phone
numbers from the Relay setup are never recorded.

### Evals

`evals/cases.jsonl` has 28 simulated caller conversations: normal quotes,
corrections, thickness in inches, word numbers, price and lead-time
questions, unknown material, quality complaints, handoff, off-topic, silence,
and calls that end without a "yes".

```bash
python3 evals/run_evals.py                          # deterministic checks (stdlib)
pip install -r requirements-evals.txt
python evals/run_evals.py --alk                     # + Future AGI ALK faithfulness
```

Results go to `evals/results.md` and `evals/results.json`.

Latest scores (28 simulated calls in `evals/cases.jsonl`, see
`evals/results.md`):

| Check | Before fix (`main`) | After fix (this branch) |
|---|---|---|
| Cases passing every check | 23/28 | 28/28 |
| No price or lead time promised | 28/28 | 28/28 |
| Every ticket field traceable to caller words | 28/28 | 28/28 |
| Quote ticket only after explicit "yes" | 28/28 | 28/28 |
| Expected outcome (ticket type and fields) | 23/28 | 28/28 |
| Expected values present in read-back | 23/28 | 28/28 |
| Future AGI ALK faithfulness, read-back (mean) | 1.0 | 1.0 |
| Future AGI ALK faithfulness, logged ticket (mean) | 0.88 | 0.8961 |

The fix: at the read-back, "change the thickness to 2 mm" used to make the
agent ask for the thickness again instead of applying 2 mm. It now applies
the new value and reads the summary back again. Details and before/after
transcripts are in `evals/results.md`.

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
