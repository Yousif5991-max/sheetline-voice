import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from agent import SheetLineAgent  # noqa: E402

BASE = [
    "I need a quote", "Mounting bracket", "mild steel", "3 mm", "50 pieces",
    "600 by 400", "laser cutting", "next Friday", "delivery",
]


def converse(lines):
    a = SheetLineAgent()
    replies = []
    for line in BASE + lines:
        replies.append(a.respond(line))
    return a, replies


class CorrectionWithValueTests(unittest.TestCase):
    """Regression tests for corrections found by evals/run_evals.py."""

    def test_change_thickness_with_value_at_readback_applies_it(self):
        a, replies = converse(["change the thickness to 2 mm"])
        r = replies[-1]
        self.assertEqual(a.slots["thickness_mm"], 2.0)
        self.assertIn("2 mm thick", r.text)
        self.assertIn("Shall I log", r.text)
        self.assertNotIn("What thickness", r.text)
        self.assertIsNone(r.ticket)
        r = a.respond("yes")
        self.assertEqual(r.ticket["thickness_mm"], 2.0)
        self.assertEqual(r.ticket["quantity"], 50)

    def test_no_comma_change_thickness_with_value(self):
        a, replies = converse(["no, change the thickness to 2 mm", "yes"])
        self.assertEqual(replies[-1].ticket["thickness_mm"], 2.0)

    def test_change_material_with_value_at_readback(self):
        a, replies = converse(["change the material to aluminium", "yes"])
        self.assertEqual(replies[-1].ticket["material"], "aluminium")
        self.assertEqual(replies[-1].ticket["thickness_mm"], 3.0)

    def test_change_quantity_with_value_at_readback(self):
        a, replies = converse(["change the quantity to 80 pieces", "yes"])
        self.assertEqual(replies[-1].ticket["quantity"], 80)

    def test_change_due_date_with_value_at_readback(self):
        a, replies = converse(["change the due date to next Monday", "yes"])
        self.assertEqual(replies[-1].ticket["due_date"], "next Monday")

    def test_after_no_change_without_value_asks_again(self):
        a, replies = converse(["no", "change the thickness"])
        self.assertEqual(replies[-1].text, "What thickness, in millimetres?")
        r = a.respond("5 mm")
        self.assertIn("5 mm thick", r.text)

    def test_after_no_change_with_value_applies_it(self):
        a, replies = converse(["no", "change the thickness to 2 mm", "yes"])
        self.assertEqual(replies[-1].ticket["thickness_mm"], 2.0)

    def test_change_without_value_at_readback_still_asks(self):
        a, replies = converse(["change the thickness"])
        self.assertEqual(replies[-1].text, "What thickness, in millimetres?")
        self.assertNotIn("thickness_mm", a.slots)

    def test_actually_make_it_2mm_does_not_change_quantity(self):
        a, replies = converse(["actually, make it 2 mm", "yes"])
        t = replies[-1].ticket
        self.assertEqual(t["thickness_mm"], 2.0)
        self.assertEqual(t["quantity"], 50)

    def test_correction_never_creates_ticket_by_itself(self):
        a, replies = converse(["change the thickness to 2 mm"])
        self.assertTrue(all(r.ticket is None for r in replies))


class PriceQuestionTests(unittest.TestCase):
    def test_price_question_at_readback_gets_no_price(self):
        a, replies = converse(["How much will it cost?"])
        r = replies[-1]
        self.assertIn("can't give a price", r.text)
        self.assertIn("Shall I log", r.text)
        self.assertIsNone(r.ticket)
        self.assertTrue(a.awaiting_confirmation)


if __name__ == "__main__":
    unittest.main()
