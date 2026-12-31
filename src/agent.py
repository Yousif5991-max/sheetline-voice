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
from dataclasses import dataclass, field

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

    # -- public API -------------------------------------------------------
    def greeting(self) -> str:
        return (
            "Thanks for calling SheetLine Voice, the sheet metal intake line. "
            "I can take a quote request, or log a quality issue. "
            "What would you like to do?"
        )

    def respond(self, user_text: str) -> Reply:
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

        self._extract(text, low)

        if self.awaiting_confirmation:
            return self._handle_confirmation(text, low)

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
            m = re.search(r"\b(?:quantity|qty|need|want|make|order)\D{0,12}?(\d+)\b", low)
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
        self.awaiting_confirmation = True
        self.last_question_slot = None
        return Reply(
            "Let me read that back. " + self._summary() + ". Shall I log this request?"
        )

    def _handle_confirmation(self, text: str, low: str) -> Reply:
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
            )
        if "change" in low:
            changes = {
                "thickness": "thickness_mm", "material": "material",
                "quantity": "quantity", "part": "part",
                "date": "due_date", "deadline": "due_date",
                "due": "due_date", "delivery": "fulfilment",
                "pickup": "fulfilment",
            }
            prompts = dict(INTAKE_FLOW)
            for word, slot in changes.items():
                if word in low and slot in prompts:
                    self.slots.pop(slot, None)
                    self.awaiting_confirmation = False
                    self.last_question_slot = slot
                    return Reply(prompts[slot])
            if "dimension" in low or "size" in low:
                for key in ("dimensions", "length_mm", "width_mm"):
                    self.slots.pop(key, None)
                self.awaiting_confirmation = False
                self.last_question_slot = "dimensions"
                return Reply(prompts["dimensions"])
            if "operation" in low:
                self.slots.pop("operations", None)
                self.slots.pop("operations_list", None)
                self.awaiting_confirmation = False
                self.last_question_slot = "operations"
                return Reply(prompts["operations"])
        if core in NO_WORDS or core.startswith("no"):
            self.awaiting_confirmation = False
            return Reply(
                "No problem. What should I change? You can say, for example, "
                "'change the thickness'."
            )
        return Reply(
            "Let me update that. " + self._summary() + ". Shall I log this request?"
        )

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
