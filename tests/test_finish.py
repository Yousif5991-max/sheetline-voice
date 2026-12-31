import base64
import hashlib
import hmac
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from relay_adapter import RelaySession  # noqa: E402
from ticket_log import append_ticket  # noqa: E402
from twilio_signature import compute_signature, validate_signature  # noqa: E402


def expected_signature(token: str, data: str) -> str:
    """Independent reference computation (not the module under test)."""
    mac = hmac.new(token.encode(), data.encode(), hashlib.sha1)
    return base64.b64encode(mac.digest()).decode()


class SignatureValidationTests(unittest.TestCase):
    TOKEN = "test-auth-token"
    URL = "wss://example.com/relay"

    def test_matches_reference_hmac_for_bare_url(self):
        sig = expected_signature(self.TOKEN, self.URL)
        self.assertEqual(compute_signature(self.TOKEN, self.URL), sig)
        self.assertTrue(validate_signature(self.TOKEN, self.URL, sig))

    def test_sorted_params_are_signed(self):
        sig = expected_signature(self.TOKEN, self.URL + "a1b2")
        self.assertTrue(
            validate_signature(self.TOKEN, self.URL, sig, {"b": "2", "a": "1"})
        )

    def test_explicit_default_port_variant(self):
        sig = expected_signature(self.TOKEN, "wss://example.com:443/relay")
        self.assertTrue(validate_signature(self.TOKEN, self.URL, sig))

    def test_root_trailing_slash_variant(self):
        sig = expected_signature(self.TOKEN, "wss://example.com")
        self.assertTrue(validate_signature(self.TOKEN, "wss://example.com/", sig))

    def test_tampered_or_missing_signature_rejected(self):
        sig = expected_signature(self.TOKEN, self.URL)
        self.assertFalse(validate_signature(self.TOKEN, self.URL, sig[:-2] + "AA"))
        self.assertFalse(validate_signature(self.TOKEN, self.URL, ""))
        self.assertFalse(validate_signature(self.TOKEN, self.URL, None))
        self.assertFalse(validate_signature("", self.URL, sig))
        self.assertFalse(
            validate_signature(self.TOKEN, "wss://evil.example/relay", sig)
        )


class ServerEnforcementTests(unittest.TestCase):
    TOKEN = "test-auth-token"

    def _ws(self, signature="", host="example.com", path="/relay"):
        headers = {"Host": host}
        if signature:
            headers["X-Twilio-Signature"] = signature
        request = SimpleNamespace(path=path, headers=headers)
        return SimpleNamespace(request=request)

    def test_valid_signature_accepted_when_token_set(self):
        import server

        sig = expected_signature(self.TOKEN, "wss://example.com/relay")
        env = {"TWILIO_AUTH_TOKEN": self.TOKEN}
        self.assertTrue(server.signature_ok(self._ws(sig), env))

    def test_missing_or_bad_signature_rejected_when_token_set(self):
        import server

        env = {"TWILIO_AUTH_TOKEN": self.TOKEN}
        self.assertFalse(server.signature_ok(self._ws(""), env))
        self.assertFalse(server.signature_ok(self._ws("bogus=="), env))

    def test_unsigned_local_mode_and_require_flag(self):
        import server

        self.assertTrue(server.signature_ok(self._ws(), {}))
        self.assertFalse(
            server.signature_ok(self._ws(), {"REQUIRE_TWILIO_SIGNATURE": "1"})
        )


class TicketLogTests(unittest.TestCase):
    def test_append_ticket_writes_jsonl_with_relay_meta(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested" / "tickets.jsonl"
            append_ticket(
                path,
                {"ref": "SL-1001", "type": "quote_intake"},
                {"call_sid": "CA1", "from": "+1000", "ignored": "x"},
            )
            append_ticket(path, {"ref": "SL-Q1001", "type": "quality"})
            lines = path.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 2)
            first = json.loads(lines[0])
            self.assertEqual(first["ticket"]["ref"], "SL-1001")
            self.assertEqual(first["relay"], {"call_sid": "CA1", "from": "+1000"})
            self.assertTrue(first["ts"])

    def test_relay_session_sends_confirmed_ticket_to_sink(self):
        seen = []
        session = RelaySession(ticket_sink=lambda ticket, meta: seen.append((ticket, meta)))
        session.handle({"type": "setup", "sessionId": "VX1", "callSid": "CA9"})
        session.handle({"type": "prompt", "voicePrompt": "I need a quote request please", "last": True})
        session.handle({
            "type": "prompt",
            "voicePrompt": (
                "A mounting bracket, mild steel, 3 mm thick, 50 pieces, "
                "600 by 400, laser cutting and bending, needed by next Friday, delivery"
            ),
            "last": True,
        })
        self.assertEqual(seen, [])  # no ticket before confirmation
        session.handle({"type": "prompt", "voicePrompt": "Yes please log it", "last": True})
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][0]["ref"], "SL-1001")
        self.assertEqual(seen[0][1].get("call_sid"), "CA9")


if __name__ == "__main__":
    unittest.main()
