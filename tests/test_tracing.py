import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import tracing  # noqa: E402
from agent import SheetLineAgent  # noqa: E402


class TracingOptionalTests(unittest.TestCase):
    def test_tracing_module_is_stdlib_only(self):
        src = (ROOT / "src" / "tracing.py").read_text(encoding="utf-8")
        top_imports = [
            line for line in src.splitlines()
            if line.startswith(("import ", "from "))
        ]
        for line in top_imports:
            self.assertNotIn("fi_instrumentation", line)
            self.assertNotIn("opentelemetry", line)

    def test_span_is_noop_when_disabled(self):
        with tracing.span("sheetline.test") as sp:
            sp.set(**{"a": 1})  # must not raise

    def test_agent_behaviour_unchanged_with_tracing_requested_but_unavailable(self):
        env = dict(os.environ, SHEETLINE_TRACING="1", SHEETLINE_LOAD_DOTENV="0")
        env.pop("FI_API_KEY", None)
        env.pop("FI_SECRET_KEY", None)
        code = (
            "import sys; sys.path.insert(0, 'src'); import tracing;"
            "from agent import SheetLineAgent; a = SheetLineAgent();"
            "a.respond('I need a quote');"
            "r = a.respond('Bracket, mild steel, 3 mm, 10 pieces, 100 by 50, laser, tomorrow, pickup');"
            "r = a.respond('yes');"
            "print(tracing.mode()); print(r.ticket['ref'], r.ticket['thickness_mm'])"
        )
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env,
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(out.stdout.splitlines()[0].startswith("off"), out.stdout)
        self.assertIn("SL-1001 3.0", out.stdout)

    def test_simulator_runs_without_tracing_packages(self):
        env = dict(os.environ, SHEETLINE_TRACE_FILE=str(ROOT / "nope.jsonl"),
                   SHEETLINE_LOAD_DOTENV="0")
        out = subprocess.run([sys.executable, "src/simulator.py", "--demo"], cwd=ROOT,
                             env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("SL-1001", out.stdout)

    def test_agent_still_works(self):
        a = SheetLineAgent()
        self.assertIn("SheetLine", a.greeting())


if __name__ == "__main__":
    unittest.main()
