# Devpost submission draft — SheetLine Voice

> DRAFT ONLY. Do not submit until the owner approves this exact text plus the
> final repo URL, phone number, and YouTube video link (placeholders below).
> Verified against the official rules at https://twilio.devpost.com/rules
> on 29 Dec 2026. Track 1: The Voice AI Agent.

## Project title
SheetLine Voice — a phone intake agent for sheet-metal fabrication

## Tagline
Call, describe the part, and hang up with a confirmed quote-request ticket.
No hold music, no missed details, no price promised by a bot.

## What it does
SheetLine Voice is a real-time voice agent on a Twilio phone number for
sheet-metal fabrication shops. Customers call in to request a quote or report
a quality problem. The agent:

1. Asks one structured question at a time — part, material, thickness,
   quantity, size, operations, due date, delivery or pickup.
2. Reads the whole request back and only logs a ticket after the caller
   confirms ("change the thickness" corrections included).
3. Switches to a QC flow when the caller reports damage, defects, wrong
   parts or late delivery, producing a ticket with an 8D starter
   (owner, problem statement, containment) for the quality team.
4. Hands off to a real person on request, passing everything collected so
   far as Relay `handoffData` — the human never re-asks answered questions.

The agent never quotes a price or promises a quality outcome on the call.
Pricing and disposition stay with the engineer/QC. That boundary is the
product: speed and completeness on intake, humans on decisions.

## How it was built
- **Twilio Conversation Relay** over WebSocket (`turnDetection="true"`):
  handles speech-to-text, text-to-speech and turn-taking. Incoming
  `setup`/`prompt` messages (transcript in `voicePrompt`, `last`/`turnState`
  marking finished turns) are translated by a small adapter; replies go back
  as `text` tokens, and handoff ends the session with structured
  `handoffData`.
- **Conversation core** (`src/agent.py`): a deterministic, provider-agnostic
  state machine. Slot extraction (materials, thickness in mm or inches,
  dimensions like "600 by 400", quantities, operations, due dates) runs on
  every caller turn, so callers can answer several questions in one breath.
  The core is unit-tested offline (19 tests, including signature
  validation and the ticket log) and runs in a local simulator
  with no Twilio account (`python3 src/simulator.py --demo`).
  Live upgrades are gated by `X-Twilio-Signature` validation in
  `src/server.py` whenever the account auth token is configured --
  unsigned upgrades are rejected before any prompt is trusted.
- **Your own LLM is welcome but not required**: the hackathon's model is
  that Twilio handles voice and you bring the brain. The deterministic core
  is the brain here, chosen so intake never invents a price, a dimension or
  a promise. An LLM orchestrator can replace/augment extraction behind the
  same `respond(transcript)` interface without touching the Relay layer.
- **New work for this hackathon**: the voice agent, Relay adapter, phone
  flow and ticket shapes were built for this submission period. It
  complements the author's earlier text-based sheet-metal quoting/CAPA
  tools; the phone intake layer is new.

## Why callers would use it
On a fab-shop floor, the person who knows the part is rarely at a desk.
Calling takes 60–90 seconds, works hands-free, and produces a complete,
confirmed ticket instead of a sticky note. For quality issues, the caller
gets a reference number and a guaranteed follow-up path instead of a
phone tree.

## Demo video script (under 3 minutes, public YouTube)
- 0:00–0:15 — Title card + one-line pitch. Show the Twilio number.
- 0:15–1:30 — **Live call 1 (quote):** dial the number. Request 50 mild-steel
  mounting brackets, 3 mm, 600×400, laser + bend, due next Friday, delivery.
  Show the read-back, correct nothing, confirm → ticket `SL-1001` on screen.
  Point out: no price quoted; engineer confirms.
- 1:30–2:15 — **Live call 2 (quality):** report scratched brackets from
  batch B-118 → QC ticket `SL-Q…` with 8D starter fields shown.
- 2:15–2:45 — "Talk to a person" moment: partial details carry over on
  handoff; nothing is re-asked.
- 2:45–3:00 — Close: repo link, license, how to run the simulator locally.

## Links to fill in at submission (owner-approved only)
- Code repository: [FILL IN public GitHub URL]
- Phone number to dial: [FILL IN Twilio number]
- Demo video: [FILL IN public YouTube URL]
- Architecture diagram: diagrams/architecture.svg

## Eligibility / rules notes (verified 29 Dec 2026, official rules page)
- Open worldwide except Brazil, Quebec, Russia, Crimea, Cuba, Iran, North
  Korea and other comprehensively sanctioned jurisdictions. Egypt is not
  excluded.
- No purchase necessary. Twilio trial needs no credit card; Conversation
  Relay requires the free hackathon promo code ($25, request by
  22 Jan 2027 12:00 pm PT, first-come) or a paid upgrade — the owner
  decides before any payment.
- Prizes (cash): Track 1 and Track 2 each $7,500 / $3,000; six honorable
  mentions at $1,500 — $30,000 total. One prize per project.
- If placed: winners return required forms (non-US winners: W-8BEN) within
  10 business days; prize delivered within 60 days after forms; winner
  pays own wiring/FX fees and taxes.

## What I learned / what's next
[Owner to approve final wording. Draft: Building the voice layer taught me
that intake quality is a conversation-design problem, not a model problem —
one question at a time, read-back before logging, and hard boundaries on
price promises. Next: plug an LLM extractor behind the same interface,
persist tickets, and add Arabic voice testing with real shop callers.]
