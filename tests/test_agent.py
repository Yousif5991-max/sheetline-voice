import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from agent import SheetLineAgent  # noqa: E402
from relay_adapter import RelaySession, normalize_incoming  # noqa: E402


class IntakeFlowTests(unittest.TestCase):
    def test_happy_path_creates_ticket_only_after_confirmation(self):
        a = SheetLineAgent()
        assert a.greeting()
        r = a.respond("I need a quote request please")
        self.assertIsNone(r.ticket)
        r = a.respond(
            "A mounting bracket, mild steel, 3 mm thick, 50 pieces, "
            "600 by 400, laser cutting and bending, needed by next Friday, delivery"
        )
        self.assertIsNone(r.ticket)  # summary first, no ticket yet
        self.assertIn("log", r.text.lower())
        r = a.respond("Yes that's all correct, please log it")
        self.assertIsNotNone(r.ticket)
        self.assertEqual(r.ticket["type"], "quote_intake")
        self.assertEqual(r.ticket["material"], "mild steel")
        self.assertEqual(r.ticket["thickness_mm"], 3.0)
        self.assertEqual(r.ticket["quantity"], 50)
        self.assertEqual(r.ticket["length_mm"], 600.0)
        self.assertFalse(r.ticket["price_quoted_on_call"])

    def test_step_by_step_questions(self):
        a = SheetLineAgent()
        a.respond("Hello, I'd like to order a part")
        r = a.respond("A steel enclosure lid")
        self.assertIsNone(r.ticket)
        a.respond("Stainless 304")
        r = a.respond("2 mm")
        # quantity is next expected question area
        self.assertTrue(r.text)

    def test_thickness_inches_converted(self):
        a = SheetLineAgent()
        a.respond("Quote for a panel")
        a.respond("mild steel, 0.125 inch thick")
        self.assertAlmostEqual(a.slots.get("thickness_mm", 0), 3.18, places=1)

    def test_no_early_ticket_on_correction(self):
        a = SheetLineAgent()
        a.respond("Quote please")
        a.respond("Bracket, mild steel, 3 mm, 10 pieces, 100 by 50, laser, tomorrow, pickup")
        r = a.respond("change the thickness")
        self.assertIsNone(r.ticket)
        r = a.respond("5 mm")
        self.assertIn("log", r.text.lower())
        r = a.respond("yes log it")
        self.assertEqual(r.ticket["thickness_mm"], 5.0)


class QualityAndHandoffTests(unittest.TestCase):
    def test_quality_issue_creates_qc_ticket(self):
        a = SheetLineAgent()
        a.respond("There's a quality issue, parts arrived damaged")
        self.assertEqual(a.mode, "quality")
        a.respond("Batch B-118 brackets, scratched")
        a.respond("Yesterday morning")
        r = a.respond("Call me back on this number")
        self.assertEqual(r.ticket["type"], "quality")
        self.assertTrue(r.ticket["ref"].startswith("SL-Q"))
        self.assertIn("containment", str(r.ticket["eight_d_starter"]))

    def test_human_handoff(self):
        a = SheetLineAgent()
        r = a.respond("Can I talk to a person please?")
        self.assertEqual(r.action, "handoff")


class RelayAdapterTests(unittest.TestCase):
    def test_setup_greets_and_partial_prompt_is_held(self):
        s = RelaySession()
        out = s.handle({"type": "setup", "sessionId": "VX1", "callSid": "CA1",
                        "from": "+10000000000", "to": "+10000000001"})
        self.assertEqual(out[0]["type"], "text")
        out = s.handle({"type": "prompt", "voicePrompt": "I need a quo",
                        "lang": "en-US", "last": False})
        self.assertEqual(out, [])

    def test_finished_prompt_replies_and_handoff_ends_session(self):
        s = RelaySession()
        s.handle({"type": "setup", "sessionId": "VX1"})
        out = s.handle({"type": "prompt", "voicePrompt": "Can I talk to a real person?",
                        "lang": "en-US", "last": True})
        self.assertEqual(out[0]["type"], "text")
        self.assertEqual(out[-1]["type"], "end")
        self.assertIn("handoff", out[-1]["handoffData"])

    def test_normalize_turnstate_end_without_last(self):
        ev = normalize_incoming({"type": "prompt", "voicePrompt": "hi",
                                 "turnState": "end"})
        self.assertEqual(ev["kind"], "prompt")


if __name__ == "__main__":
    unittest.main()
