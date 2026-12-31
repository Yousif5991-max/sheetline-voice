# Twilio Voice AI — verified facts + pre-submit checklist

Verified 29 Dec 2026 from https://twilio.devpost.com/rules and
https://www.twilio.com/docs/voice/conversationrelay/websocket-messages .
Nothing here authorizes registration, account creation, payment or
submission — the owner approves each of those explicitly.

## Verified rules (official page)
- Period: 1 Dec 2026 9:00 am PT – **25 Jan 2027 5:00 pm PT**
  (= 26 Jan 2027 03:00 Cairo). Judging 4–16 Feb; winners 19 Feb 2027.
- Prize pool $30,000 cash: Track 1 Voice AI Agent $7,500 / $3,000;
  Track 2 NPC $7,500 / $3,000; 6 × $1,500 honorable mentions.
  One prize per project.
- Eligibility: age of majority; excludes Brazil, Quebec, Russia, Crimea,
  Cuba, Iran, North Korea and any comprehensively sanctioned jurisdiction.
  **Egypt is eligible** (not in the exclusion list).
- No purchase necessary to enter or win.
- Build: real-time interactive voice agent via Conversation Relay or
  Agent Connect (recommended), Media Streams, or Elastic SIP Trunking.
  This draft uses Conversation Relay.
- Project must provide a phone number for judges to dial (or outbound
  trigger to a judge's number), and stay free for judge testing until
  judging ends.
- New projects, or existing ones significantly modified after
  1 Dec 2026 with the update explained. This voice layer is new.
- Submission needs: public GitHub/GitLab/Bitbucket repo with open-source
  license file visible in About; text description; demo video <3 min,
  public on YouTube; the phone number used.
- Twilio account required to build. Free trial: no credit card, 30 days,
  75 voice minutes — but **Conversation Relay is not on trial accounts**.
- Hackathon promo code: $25, one per entrant, request by
  **22 Jan 2027 12:00 pm PT** (= 22:00 Cairo), first-come while supplies
  last, ~3 business days to process (no fulfilment 23 Dec–4 Jan),
  expires 25 Jan 2027 5:00 pm PT. No cash value.
- If a prize is won: return required forms within 10 business days
  (non-US: W-8BEN); prize delivered within 60 days after forms;
  winner bears wiring/FX fees and own taxes.

## Effort / risk notes
- Highest-value item on the shortlist ($30k pool, latest deadline).
- Main risks are operational, not prize verification: live-call proof
  (audio quality, turn detection), promo-code availability, judge-call
  availability/free testing window, and the 3-minute video.
- Conversation Relay message shapes in code were verified against current
  Twilio docs; the live WebSocket path is **not yet tested** (no account).

## Owner-only steps before anything is submitted
- [ ] Approve project pitch + `SUBMISSION.md` text exactly as final.
- [ ] Approve creating a Twilio account (which email/account identity).
- [ ] Request the $25 promo code by 22 Jan 2027 (free form; no payment).
      Any paid upgrade beyond promo/trial needs separate explicit approval.
- [ ] Approve buying/keeping a Twilio phone number (cost shown first).
- [ ] Approve publishing the repo publicly on GitHub (MIT `LICENSE`
      included) — note the GitHub/Devpost/YouTube accounts will show.
- [ ] Record + approve uploading the <3 min demo video to YouTube.
- [ ] Final exact approval of the Devpost submission (text + files +
      accounts used) before pressing submit. Nothing has been submitted.

## Build status in this draft
- [x] Conversation core (`src/agent.py`): quote intake, confirmation,
      corrections, QC/8D-starter flow, human handoff. Core tests pass
      (19 tests total including signature/ticket-log modules).
- [x] Relay adapter (`src/relay_adapter.py`): verified setup/prompt/text/end
      shapes; partial prompts held; handoff carries ticket JSON.
- [x] Local simulator + scripted demos (`src/simulator.py --demo`,
      `--demo-quality`) — both run clean end-to-end offline.
- [x] WebSocket server starter (`src/server.py`) — compiles; NOT yet run
      against live Twilio (see signature-validation TODO in README).
- [x] Submission texts, demo script, architecture diagram, MIT license.
- [ ] Live Twilio call test (needs account + promo + number — owner steps).
- [x] Twilio signature validation enforced in server when
      `TWILIO_AUTH_TOKEN` is set (`src/twilio_signature.py` +
      `signature_ok()` in `src/server.py`); 19/19 tests pass, including a
      local live-upgrade test (unsigned rejected 1008, correctly signed
      accepted). Not yet proven against a real Twilio call.
- [x] Ticket log beyond console: confirmed tickets append to JSONL
      (`TICKET_LOG_PATH`, `src/ticket_log.py`). Multi-instance database
      persistence remains a production-shop item, not a hackathon blocker.
- [x] `Dockerfile` + `.env.example` ready for owner-approved hosting
      (nothing deployed).
- [ ] Phone number, repo URL, video URL filled into SUBMISSION.md.
