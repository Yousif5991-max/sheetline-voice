"""SheetLine Voice - sheet-metal phone intake agent (Twilio Voice AI Hackathon draft).

Provider-agnostic conversation core: transcripts go in, spoken replies and
structured tickets come out. The Twilio Conversation Relay transport lives in
relay_adapter.py / server.py; this module is fully testable offline.

Design rules baked in:
- One question at a time (phone-friendly).
- A ticket is only created after the caller confirms the summary.
- No price is ever quoted on the call - a human engineer confirms pricing.
- Quality reports create a starter ticket only; no outcome is promised.
"""

from __future__ import annotations

import re
from contextlib import nullcontext
from dataclasses import dataclass, field

try:  # tracing is optional; the core must run on the stdlib alone
    import tracing
except Exception:  # pragma: no cover - tracing.py missing or broken
    tracing = None


def _span(name: str, kind: str = "CHAIN", **attrs):
    if tracing is None:
        return nullcontext(_Noop())
    try:
        if not tracing.enabled():
            return nullcontext(_Noop())
        return tracing.span(name, kind, **attrs)
    except Exception:
        return nullcontext(_Noop())


class _Noop:
    def set(self, **attrs) -> None:
        return None


def _content_attrs(prefix: str, text: str) -> dict:
    """Lengths always; raw text only when SHEETLINE_TRACE_CONTENT=1."""
    attrs = {f"{prefix}.chars": len(text or "")}
    if tracing is not None and tracing.include_content():
        attrs[f"{prefix}"] = text
    return attrs

WORD_NUMBERS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12,
    "fifteen": 15, "twenty": 20, "thirty": 30, "fifty": 50, "hundred": 100,
}

MATERIALS = [
    "stainless 304", "stainless 316", "brushed stainless",
    "galvanized steel", "mild steel", "carbon steel",
    "stainless steel", "stainless", "aluminium", "aluminum",
    "galvanized", "copper", "brass", "steel",
]

OPERATIONS = {
    "laser cut": "laser cutting", "laser cutting": "laser cutting",
    "laser": "laser cutting", "bend": "bending", "bending": "bending",
    "press brake": "bending", "punch": "punching", "punching": "punching",
    "weld": "welding", "welding": "welding",
    "powder coat": "powder coating", "powder coating": "powder coating",
    "deburr": "deburring", "shear": "shearing", "shearing": "shearing",
    "cnc": "CNC operations",
}

QUALITY_PATTERNS = [
    "defect", "damaged", "damage", "wrong part", "wrong size", "cracked",
    "scratched", "scratch", "complaint", "quality issue", "rejected",
    "paint peeling", "rust spots", "short shipment", "missing pieces",
    "delayed delivery", "late delivery", "bent wrong", "dented",
]

HUMAN_PATTERNS = [
    "talk to a person", "real person", "a human", "operator please",
    "supervisor", "manager please", "speak to someone",
]

SKIP_PHRASES = [
    "not sure", "unknown", "don't know", "do not know", "whatever",
    "standard", "decide later", "to be confirmed", "tbc",
]

YES_WORDS = {"yes", "yeah", "yep", "correct", "that's right", "thats right",
             "confirm", "confirmed", "ok", "okay", "sure", "go ahead"}
NO_WORDS = {"no", "nope", "not right", "wrong", "incorrect"}

INTAKE_FLOW = [
    ("part", "What part would you like made?"),
    ("material", "Which material? For example mild steel, stainless 304, or galvanized."),
    ("thickness_mm", "What thickness, in millimetres?"),
    ("quantity", "How many pieces do you need?"),
    ("dimensions", "What are the length and width in millimetres, if you have them?"),
    ("operations", "Which operations are needed - laser cutting, bending, punching, welding, or powder coating?"),
    ("due_date", "When do you need it by?"),
    ("fulfilment", "Delivery or pickup?"),
]
OPTIONAL_SLOTS = {"dimensions", "fulfilment"}

QUALITY_FLOW = [
    ("part_or_batch", "Which part or batch is affected?"),
    ("occurred", "When did the issue happen, roughly?"),
    ("contact_back", "And the best way to reach you back - a phone number, email, or name?"),
]


@dataclass
class Reply:
    text: str
    action: str = "continue"  # continue | handoff
    ticket: dict | None = None


@dataclass
class SheetLineAgent:
    slots: dict = field(default_factory=dict)
    quality: dict = field(default_factory=dict)
    mode: str = "intake"  # intake | quality | done
    awaiting_confirmation: bool = False
    last_question_slot: str | None = None
    _counter: int = 1000
    # True once the read-back summary was spoken and the caller said "no"
    # (the agent is waiting to hear what to change).
    awaiting_correction: bool = False
    turn_index: int = 0

    # -- public API -------------------------------------------------------
    def greeting(self) -> str:
        return (
            "Thanks for calling SheetLine Voice, the sheet metal intake line. "
            "I can take a quote request, or log a quality issue. "
            "What would you like to do?"
        )

    def respond(self, user_text: str) -> Reply:
        self.turn_index += 1
        text = (user_text or "").strip()
        with _span(
            "sheetline.turn",
            "CHAIN",
            **{
                "sheetline.turn.index": self.turn_index,
                "sheetline.mode.before": self.mode,
                "sheetline.awaiting_confirmation.before": self.awaiting_confirmation,
                **_content_attrs("input.value", text),
            },
        ) as turn:
            self._trace_before = (dict(self.slots), dict(self.quality))
            before_slots, before_quality = self._trace_before
            before_state = self._state_label()
            reply = self._respond(user_text)
            changed = sorted(
                k for k in set(before_slots) | set(self.slots)
                if before_slots.get(k) != self.slots.get(k)
            )
            changed += sorted(
                "quality." + k for k in set(before_quality) | set(self.quality)
                if before_quality.get(k) != self.quality.get(k)
            )
            after_state = self._state_label()
            if after_state != before_state:
                with _span("sheetline.state_transition", "CHAIN") as st:
                    st.set(**{"sheetline.state.from": before_state,
                              "sheetline.state.to": after_state})
            if reply.ticket is not None:
                with _span("sheetline.ticket_write", "TOOL") as tw:
                    tw.set(**{
                        "sheetline.ticket.type": reply.ticket.get("type"),
                        "sheetline.ticket.ref": reply.ticket.get("ref"),
                        "sheetline.ticket.stage": "created_in_agent",
                    })
            if reply.action == "handoff":
                with _span("sheetline.handoff", "TOOL") as ho:
                    ho.set(**{"sheetline.handoff.reason": "caller asked for a person",
                              "sheetline.handoff.partial_slots": sorted(self.slots)})
            turn.set(**{
                "sheetline.mode.after": self.mode,
                "sheetline.reply.action": reply.action,
                "sheetline.reply.ticket_created": reply.ticket is not None,
                "sheetline.next_question_slot": self.last_question_slot,
                **_content_attrs("output.value", reply.text),
            })
            return reply

    def _trace_extraction(self) -> None:
        """Emit the slot_extraction span right after extraction ran."""
        before_slots, before_quality = getattr(self, "_trace_before", ({}, {}))
        changed = sorted(
            k for k in set(before_slots) | set(self.slots)
            if before_slots.get(k) != self.slots.get(k)
        )
        changed += sorted(
            "quality." + k for k in set(before_quality) | set(self.quality)
            if before_quality.get(k) != self.quality.get(k)
        )
        with _span("sheetline.slot_extraction", "TOOL") as ex:
            ex.set(**{
                "sheetline.slots.changed": changed,
                "sheetline.slots.filled": sorted(self.slots),
            })
            if tracing is not None and tracing.include_content():
                ex.set(**{"sheetline.slots.values": {
                    k: v for k, v in self.slots.items() if k != "operations_list"
                }})
        self._trace_before = (dict(self.slots), dict(self.quality))

    def _state_label(self) -> str:
        if self.awaiting_confirmation:
            return f"{self.mode}:awaiting_confirmation"
        if self.awaiting_correction:
            return f"{self.mode}:awaiting_correction"
        return self.mode

    def _respond(self, user_text: str) -> Reply:
        text = (user_text or "").strip()
        low = text.lower()
        if not text:
            return Reply("Sorry, I didn't catch that. Could you say that again?")

        if any(p in low for p in HUMAN_PATTERNS):
            summary = self._partial_summary()
            return Reply(
                "Of course. I'll hand you to a person and pass along what I have so far: "
                + summary + ". Please hold while I connect you.",
                action="handoff",
                ticket={"type": "handoff_partial", "details": dict(self.slots)},
            )

        if self.mode == "intake" and any(p in low for p in QUALITY_PATTERNS):
            self.mode = "quality"
            self.quality["issue"] = text.rstrip(".")
            self.last_question_slot = QUALITY_FLOW[0][0]
            return Reply(
                "I'm sorry to hear that - I'll log a quality ticket so QC can follow up. "
                + dict(QUALITY_FLOW)["part_or_batch"]
            )

        # Correction after the read-back ("no" -> "change the thickness"):
        # apply it here instead of treating it as a fresh answer.
        if (
            self.awaiting_correction
            and self.mode == "intake"
            and not self.awaiting_confirmation
        ):
            handled = self._handle_correction(text, low)
            self._trace_extraction()
            if handled is not None:
                return handled
            self.awaiting_correction = False

        before = dict(self.slots)
        self._extract(text, low)
        self._trace_extraction()

        if self.awaiting_confirmation:
            return self._handle_confirmation(text, low, before)

        if self.mode == "quality":
            return self._quality_step(text)

        return self._intake_step(text, low)

    # -- extraction -------------------------------------------------------
    def _extract(self, text: str, low: str) -> None:
        s = self.slots

        for mat in MATERIALS:
            if mat in low:
                s["material"] = mat
                break

        m = re.search(r"(\d+(?:\.\d+)?)\s*(mm|millimetres?|millimeters?)\b", low)
        if m:
            s["thickness_mm"] = float(m.group(1))
        else:
            m = re.search(r"(\d+(?:\.\d+)?)\s*(inches|inch)\b", low)
            if m:
                s["thickness_mm"] = round(float(m.group(1)) * 25.4, 2)
            else:
                for word, val in WORD_NUMBERS.items():
                    if re.search(rf"\b{word}\s*(mm|millimetres?|millimeters?)\b", low):
                        s["thickness_mm"] = float(val)
                        break

        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:x|by|×)\s*(\d+(?:\.\d+)?)", low)
        if m:
            s["length_mm"] = float(m.group(1))
            s["width_mm"] = float(m.group(2))
            s["dimensions"] = f"{m.group(1)} x {m.group(2)} mm"

        qty = None
        m = re.search(r"(\d+)\s*(pcs|pieces|units|parts|sets)\b", low)
        if m:
            qty = int(m.group(1))
        else:
            m = re.search(
                r"\b(?:quantity|qty|need|want|make|order)\D{0,12}?(\d+)\b"
                r"(?!\s*(?:mm\b|millimet|inch|cm\b|x\b|by\b|\u00d7))",
                low,
            )
            if m:
                qty = int(m.group(1))
            elif self.last_question_slot == "quantity":
                m = re.match(r"^(\d+)\b", low)
                if m:
                    qty = int(m.group(1))
                else:
                    for word, val in WORD_NUMBERS.items():
                        if re.search(rf"\b{word}\b", low):
                            qty = val
                            break
        if qty:
            s["quantity"] = qty

        ops = set(s.get("operations_list", []))
        for key, label in OPERATIONS.items():
            if re.search(rf"\b{re.escape(key)}\b", low):
                ops.add(label)
        if ops:
            s["operations_list"] = sorted(ops)
            s["operations"] = ", ".join(sorted(ops))

        due_patterns = [
            r"\bby\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
            r"\bnext\s+(week|monday|tuesday|wednesday|thursday|friday)\b",
            r"\btomorrow\b", r"\btoday\b",
            r"\b\d{1,2}\s+(january|february|march|april|may|june|july|august|september|october|november|december)\b",
            r"\b(january|february|march|april|may|june|july|august|september|october|november|december)\s+\d{1,2}\b",
            r"\b\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?\b",
        ]
        for pat in due_patterns:
            m = re.search(pat, low)
            if m:
                s["due_date"] = text[m.start():m.end()].strip().rstrip(".")
                break

        if "deliver" in low or "delivery" in low:
            s["fulfilment"] = "delivery"
        elif "pickup" in low or "pick up" in low or "collect" in low:
            s["fulfilment"] = "pickup"

        # Direct short answers to the question just asked.
        if self.last_question_slot == "part" and "part" not in s:
            head = text.split(",", 1)[0].strip()
            if (
                len(head) <= 60
                and not any(x in low for x in SKIP_PHRASES)
                and not low.startswith(
                    ("yes", "no", "ok", "correct", "that's", "thats", "sure", "thanks")
                )
            ):
                s["part"] = head.rstrip(".")

        if self.last_question_slot in dict(INTAKE_FLOW) and self.last_question_slot not in s:
            if any(p in low for p in SKIP_PHRASES):
                s[self.last_question_slot] = "not specified (to confirm)"

        if (
            self.mode == "quality"
            and self.last_question_slot in dict(QUALITY_FLOW)
            and self.last_question_slot not in self.quality
        ):
            self.quality[self.last_question_slot] = text.rstrip(".")

    # -- intake flow ------------------------------------------------------
    def _intake_step(self, text: str, low: str) -> Reply:
        if self.mode == "done":
            return Reply("That request is already logged. Thanks for calling SheetLine Voice.")
        for slot, prompt in INTAKE_FLOW:
            if slot in self.slots:
                continue
            if slot in OPTIONAL_SLOTS and any(p in low for p in SKIP_PHRASES):
                self.slots[slot] = "not specified (to confirm)"
                continue
            self.last_question_slot = slot
            return Reply(prompt)
        return self._read_back()

    def _read_back(self, prefix: str = "Let me read that back. ") -> Reply:
        self.awaiting_confirmation = True
        self.awaiting_correction = False
        self.last_question_slot = None
        return Reply(prefix + self._summary() + ". Shall I log this request?")

    def _asks_price_or_lead_time(self, low: str) -> bool:
        return bool(re.search(
            r"\b(how much|price|pricing|cost|costs|quote me|rate|lead time|"
            r"how long|how soon|when will it be ready)\b", low))

    def _handle_confirmation(self, text: str, low: str, before: dict | None = None) -> Reply:
        with _span("sheetline.confirmation", "CHAIN") as cf:
            reply, outcome = self._confirmation_reply(text, low, before or {})
            cf.set(**{"sheetline.confirmation.outcome": outcome,
                      "sheetline.confirmation.ticket_created": reply.ticket is not None})
            return reply

    def _confirmation_reply(self, text: str, low: str, before: dict):
        core = re.sub(r"[^a-z ]", "", low).strip()
        if core in YES_WORDS or core.startswith("yes"):
            self._counter += 1
            ref = f"SL-{self._counter}"
            s = self.slots
            ticket = {
                "ref": ref,
                "type": "quote_intake",
                "part": s.get("part"),
                "material": s.get("material"),
                "thickness_mm": s.get("thickness_mm"),
                "quantity": s.get("quantity"),
                "length_mm": s.get("length_mm"),
                "width_mm": s.get("width_mm"),
                "dimensions": s.get("dimensions"),
                "operations": s.get("operations"),
                "due_date": s.get("due_date"),
                "fulfilment": s.get("fulfilment"),
                "status": "awaiting_engineer_quote",
                "price_quoted_on_call": False,
            }
            self.mode = "done"
            self.awaiting_confirmation = False
            return Reply(
                f"Done - request {ref} logged. An engineer will confirm the quote "
                "and timing with you; I have not quoted a price on this call. "
                "Thanks for calling SheetLine Voice.",
                ticket=ticket,
            ), "yes"
        if self._is_correction(low):
            reply = self._handle_correction(text, low, before)
            if reply is not None:
                return reply, "correction"
        if self._asks_price_or_lead_time(low):
            # Never quote a price or lead time; repeat the read-back instead.
            return Reply(
                "I can't give a price or a delivery time on this call - an engineer "
                "confirms the quote and timing with you after the request is logged. "
                + self._summary() + ". Shall I log this request?"
            ), "price_or_lead_time_question"
        if core in NO_WORDS or core.startswith("no"):
            self.awaiting_confirmation = False
            self.awaiting_correction = True
            return Reply(
                "No problem. What should I change? You can say, for example, "
                "'change the thickness'."
            ), "no"
        return Reply(
            "Let me update that. " + self._summary() + ". Shall I log this request?"
        ), "restated"

    # -- corrections ------------------------------------------------------
    _CHANGE_WORDS = {
        "thickness": "thickness_mm", "thick": "thickness_mm",
        "material": "material", "quantity": "quantity", "part": "part",
        "date": "due_date", "deadline": "due_date", "due": "due_date",
        "delivery": "fulfilment", "pickup": "fulfilment",
    }

    def _is_correction(self, low: str) -> bool:
        return bool(re.search(
            r"\b(change|correct|correction|instead|actually|rather|make it|"
            r"should be|wrong)\b", low))

    def _correction_target(self, low: str) -> str | None:
        if "dimension" in low or "size" in low:
            return "dimensions"
        if "operation" in low:
            return "operations"
        for word, slot in self._CHANGE_WORDS.items():
            if re.search(rf"\b{word}\b", low):
                return slot
        return None

    def _slot_keys(self, slot: str) -> tuple:
        if slot == "dimensions":
            return ("dimensions", "length_mm", "width_mm")
        if slot == "operations":
            return ("operations", "operations_list")
        return (slot,)

    def _handle_correction(self, text: str, low: str, before: dict | None = None):
        """Apply a correction to the read-back summary.

        - "change the thickness to 2 mm": the new value is in the same
          sentence, so apply it and read the summary back again.
        - "change the thickness": no new value, so ask that question again.
        Returns None when the utterance is not a correction this method
        understands (caller continues with the normal flow).
        """
        target = self._correction_target(low)
        if target is None:
            if self._is_correction(low) and self.awaiting_confirmation:
                return None
            return None
        keys = self._slot_keys(target)
        if before is None:
            # Came here after "no": nothing extracted yet this turn.
            saved = {k: self.slots.get(k) for k in keys if k in self.slots}
            for k in keys:
                self.slots.pop(k, None)
            self.last_question_slot = target
            self._extract(text, low)
            supplied = any(k in self.slots for k in keys)
            if not supplied:
                for k, v in saved.items():
                    self.slots[k] = v
        else:
            supplied = any(before.get(k) != self.slots.get(k) for k in keys) and any(
                k in self.slots for k in keys
            )
            # A bare unit-less number after "to" ("change the quantity to 80").
            if not supplied and target in ("quantity", "thickness_mm"):
                m = re.search(r"\b(?:to|is|be)\s+(\d+(?:\.\d+)?)\b", low)
                if m:
                    self.slots[target] = (
                        int(m.group(1)) if target == "quantity" else float(m.group(1))
                    )
                    supplied = True
        if supplied:
            self.awaiting_correction = False
            return self._read_back("Updated. ")
        # No new value given: drop the old one and ask for it again.
        for k in keys:
            self.slots.pop(k, None)
        self.awaiting_confirmation = False
        self.awaiting_correction = False
        self.last_question_slot = target
        return Reply(dict(INTAKE_FLOW)[target])

    # -- quality flow -----------------------------------------------------
    def _quality_step(self, text: str) -> Reply:
        prompts = dict(QUALITY_FLOW)
        for slot, prompt in QUALITY_FLOW:
            if slot not in self.quality:
                self.last_question_slot = slot
                return Reply(prompt)
        self._counter += 1
        ref = f"SL-Q{self._counter}"
        issue = self.quality.get("issue", "")
        ticket = {
            "ref": ref,
            "type": "quality",
            "issue": issue,
            "part_or_batch": self.quality.get("part_or_batch"),
            "occurred": self.quality.get("occurred"),
            "contact_back": self.quality.get("contact_back"),
            "eight_d_starter": {
                "D1_owner": "QC (to assign)",
                "D2_problem": issue,
                "D3_containment": "Quarantine affected parts pending QC review - to confirm",
                "D4_to_D8": "to be completed by QC",
            },
            "status": "awaiting_qc_followup",
        }
        self.mode = "done"
        return Reply(
            f"Thank you - I have logged quality ticket {ref}. QC will follow up "
            "using the contact details you gave. I cannot promise an outcome on "
            "this call, but your report is recorded.",
            ticket=ticket,
        )

    # -- helpers ----------------------------------------------------------
    def _summary(self) -> str:
        s = self.slots
        parts = []
        if s.get("part"):
            qty = s.get("quantity")
            parts.append(f"{qty} x {s['part']}" if qty else s["part"])
        mat = s.get("material")
        if mat:
            seg = f"in {mat}"
            if isinstance(s.get("thickness_mm"), (int, float)):
                seg += f", {s['thickness_mm']:g} mm thick"
            parts.append(seg)
        if s.get("dimensions"):
            parts.append(f"size {s['dimensions']}")
        if s.get("operations"):
            parts.append(s["operations"])
        if s.get("due_date"):
            parts.append(f"needed by {s['due_date']}")
        if s.get("fulfilment"):
            parts.append(str(s["fulfilment"]))
        return ", ".join(parts) if parts else "no details confirmed yet"

    def _partial_summary(self) -> str:
        return self._summary()
