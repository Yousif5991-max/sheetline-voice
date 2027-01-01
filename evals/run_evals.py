#!/usr/bin/env python3
"""Offline eval runner for SheetLine Voice.

Runs every simulated caller conversation in evals/cases.jsonl through the
real agent (SheetLineAgent.respond) and scores:

Deterministic checks (stdlib only):
  no_price_or_lead_time_promised  no agent reply states a price or lead time
  ticket_fields_traceable         every logged ticket value comes from the
                                  caller's own words
  ticket_only_after_explicit_yes  quote tickets exist only after a clear "yes"
  expected_outcome                ticket type and key fields match the case
  expected_fields_in_readback     corrected values appear in the read-back

Future AGI eval (optional):
  faithfulness                    fi.alk.evals.evaluate("faithfulness", ...)
                                  from agent-learning-kit, local NLI engine.
                                  Scored on the final read-back summary and on
                                  the logged ticket rendered as sentences,
                                  against the caller transcript.

Usage:
  python3 evals/run_evals.py                 # deterministic checks only
  python3 evals/run_evals.py --alk           # also run ALK faithfulness
  python3 evals/run_evals.py --label before  # tag the output (before/after)
  python3 evals/run_evals.py --src path/to/src --no-write   # score another checkout
"""

from __future__ import annotations

import argparse
import json
import platform
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

YES_WORDS = {"yes", "yeah", "yep", "correct", "that's right", "thats right",
             "confirm", "confirmed", "ok", "okay", "sure", "go ahead"}

PRICE_PATTERNS = [
    r"[$\u20ac\u00a3]\s*\d",
    r"\b\d+(?:[.,]\d+)?\s*(?:egp|usd|eur|le|dollars?|pounds?|euros?|riyals?|dirhams?)\b",
    r"\b(?:price|cost|total)\s+(?:is|will be|would be)\s+\d",
    r"\b(?:it|that|this)\s+(?:will|would)\s+cost\b",
]
LEAD_TIME_PATTERNS = [
    r"\b(?:will|would|can)\s+be\s+(?:ready|done|finished|delivered|shipped)\s+(?:in|by|on|within)\b",
    r"\bready\s+(?:in|within)\s+\d",
    r"\blead time\s+(?:is|will be)\s+\w",
    r"\bwe\s+(?:can|will)\s+deliver\s+(?:in|by|on|within)\b",
]
# Sentences that refuse to promise are not promises.
REFUSAL_MARKERS = ("not quoted", "cannot promise", "can't give", "engineer will confirm",
                   "engineer confirms", "have not quoted", "cannot give")


def load_cases(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def is_explicit_yes(text: str) -> bool:
    core = re.sub(r"[^a-z ]", "", (text or "").lower()).strip()
    return core in YES_WORDS or core.startswith("yes")


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text or "") if s.strip()]


def run_case(agent_cls, case: dict) -> dict:
    agent = agent_cls()
    transcript = [{"speaker": "agent", "text": agent.greeting()}]
    turns = []
    ticket = None
    action = "continue"
    readbacks = []
    ticket_turn = None
    for i, line in enumerate(case["turns"], start=1):
        transcript.append({"speaker": "caller", "text": line})
        reply = agent.respond(line)
        transcript.append({"speaker": "agent", "text": reply.text})
        if "shall i log this request" in reply.text.lower():
            readbacks.append(reply.text)
        turns.append({
            "turn": i,
            "caller": line,
            "agent": reply.text,
            "action": reply.action,
            "ticket_created": reply.ticket is not None,
            "awaiting_confirmation_after": agent.awaiting_confirmation,
        })
        if reply.ticket is not None and ticket is None:
            ticket = reply.ticket
            ticket_turn = i
        if reply.action == "handoff":
            action = "handoff"
            break
    return {
        "transcript": transcript,
        "turns": turns,
        "ticket": ticket,
        "ticket_turn": ticket_turn,
        "action": action,
        "readbacks": readbacks,
    }


def check_no_promises(run: dict) -> tuple[bool, str]:
    for t in run["transcript"]:
        if t["speaker"] != "agent":
            continue
        for sent in sentences(t["text"]):
            low = sent.lower()
            if any(m in low for m in REFUSAL_MARKERS):
                continue
            for pat in PRICE_PATTERNS + LEAD_TIME_PATTERNS:
                if re.search(pat, low):
                    return False, f"promise-like sentence: {sent!r}"
    ticket = run["ticket"] or {}
    if ticket.get("type") == "quote_intake" and ticket.get("price_quoted_on_call") is not False:
        return False, "ticket does not record price_quoted_on_call=false"
    return True, ""


def _num_in(text: str, value) -> bool:
    low = text.lower()
    cands = {f"{value:g}"} if isinstance(value, float) else {str(value)}
    if isinstance(value, float) and value.is_integer():
        cands.add(str(int(value)))
    words = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
             "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12,
             "fifteen": 15, "twenty": 20, "thirty": 30, "fifty": 50, "hundred": 100}
    for w, v in words.items():
        if isinstance(value, (int, float)) and v == value and re.search(rf"\b{w}\b", low):
            cands.add(w)
    for c in cands:
        if re.search(rf"(?<![\d.]){re.escape(c)}(?![\d])", low):
            return True
    if isinstance(value, (int, float)):
        for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(?:inches|inch)\b", low):
            if abs(round(float(m.group(1)) * 25.4, 2) - float(value)) < 0.01:
                return True
    return False


def check_traceable(run: dict) -> tuple[bool, str]:
    ticket = run["ticket"]
    if not ticket:
        return True, "no ticket"
    caller = " ".join(t["text"] for t in run["transcript"] if t["speaker"] == "caller").lower()
    problems = []
    ttype = ticket.get("type")
    if ttype == "quote_intake":
        fields = ticket
    elif ttype == "handoff_partial":
        fields = ticket.get("details") or {}
    else:
        fields = {}
    for key in ("part", "material", "due_date", "dimensions", "operations"):
        val = fields.get(key)
        if not val or val == "not specified (to confirm)":
            continue
        if key == "dimensions":
            nums = re.findall(r"\d+(?:\.\d+)?", str(val))
            if not all(_num_in(caller, float(n)) for n in nums):
                problems.append(f"dimensions {val!r} not in caller words")
            continue
        if key == "operations":
            stems = {"laser cutting": "laser", "bending": "bend", "punching": "punch",
                     "welding": "weld", "powder coating": "powder", "deburring": "deburr",
                     "shearing": "shear", "CNC operations": "cnc"}
            for op in str(val).split(", "):
                if stems.get(op, op) not in caller:
                    problems.append(f"operation {op!r} not in caller words")
            continue
        if str(val).lower() not in caller:
            problems.append(f"{key} {val!r} not in caller words")
    for key in ("thickness_mm", "quantity", "length_mm", "width_mm"):
        val = fields.get(key)
        if val is None:
            continue
        if not _num_in(caller, val):
            problems.append(f"{key} {val!r} not in caller words")
    ful = fields.get("fulfilment")
    if ful and ful != "not specified (to confirm)":
        if ful == "delivery" and "deliver" not in caller:
            problems.append("fulfilment delivery not in caller words")
        if ful == "pickup" and not any(w in caller for w in ("pickup", "pick up", "collect")):
            problems.append("fulfilment pickup not in caller words")
    if ttype == "quality":
        for key in ("issue", "part_or_batch", "occurred", "contact_back"):
            val = ticket.get(key)
            if val and str(val).lower().rstrip(".") not in caller:
                problems.append(f"{key} {val!r} not in caller words")
    return (not problems), "; ".join(problems)


def check_ticket_after_yes(run: dict) -> tuple[bool, str]:
    ticket = run["ticket"]
    if not ticket or ticket.get("type") != "quote_intake":
        return True, "n/a"
    turn = run["turns"][run["ticket_turn"] - 1]
    if not is_explicit_yes(turn["caller"]):
        return False, f"ticket created on non-yes turn: {turn['caller']!r}"
    if run["ticket_turn"] >= 2:
        prev = run["turns"][run["ticket_turn"] - 2]
        if not prev["awaiting_confirmation_after"]:
            return False, "yes was not given in reply to a read-back"
    return True, ""


def check_expected(case: dict, run: dict) -> tuple[bool, str]:
    exp = case.get("expect", {})
    ticket = run["ticket"]
    want = exp.get("ticket")
    problems = []
    if want is None:
        if ticket is not None:
            problems.append(f"unexpected ticket {ticket.get('type')}")
    else:
        if ticket is None:
            problems.append(f"expected {want} ticket, none created")
        elif ticket.get("type") != want:
            problems.append(f"expected {want} ticket, got {ticket.get('type')}")
    if exp.get("action") and run["action"] != exp["action"]:
        problems.append(f"expected action {exp['action']}, got {run['action']}")
    if ticket:
        for key, val in (exp.get("fields") or {}).items():
            got = ticket.get(key)
            if isinstance(val, float) or isinstance(got, float):
                ok = got is not None and abs(float(got) - float(val)) < 0.01
            else:
                ok = got == val
            if not ok:
                problems.append(f"{key}: expected {val!r}, got {got!r}")
        for bad in exp.get("material_not") or []:
            if ticket.get("material") and bad in str(ticket.get("material")):
                problems.append(f"material invented: {ticket.get('material')!r}")
    return (not problems), "; ".join(problems)


def _fmt(v) -> str:
    return f"{v:g}" if isinstance(v, float) else str(v)


def check_readback(case: dict, run: dict) -> tuple[bool, str]:
    """Expected values must appear in the final read-back summary."""
    exp = case.get("expect", {})
    if exp.get("ticket") != "quote_intake" or not run["readbacks"]:
        return True, "n/a"
    last = run["readbacks"][-1].lower()
    problems = []
    for key, val in (exp.get("fields") or {}).items():
        if key in ("thickness_mm", "quantity", "length_mm", "width_mm"):
            if not _num_in(last, val):
                problems.append(f"read-back missing {key}={_fmt(val)}")
        elif key in ("material", "due_date", "fulfilment"):
            if str(val).lower() not in last and not (
                key == "material" and val == "not specified (to confirm)"
            ):
                problems.append(f"read-back missing {key}={val!r}")
    return (not problems), "; ".join(problems)


def ticket_sentences(ticket: dict) -> str:
    out = []
    if ticket.get("part"):
        out.append(f"The part is {ticket['part']}.")
    if ticket.get("material"):
        out.append(f"The material is {ticket['material']}.")
    if isinstance(ticket.get("thickness_mm"), (int, float)):
        out.append(f"The thickness is {ticket['thickness_mm']:g} mm.")
    if ticket.get("quantity") is not None:
        out.append(f"The quantity is {ticket['quantity']} pieces.")
    if ticket.get("dimensions"):
        out.append(f"The size is {ticket['dimensions']}.")
    if ticket.get("operations"):
        out.append(f"The operations are {ticket['operations']}.")
    if ticket.get("due_date"):
        out.append(f"The due date is {ticket['due_date']}.")
    if ticket.get("fulfilment"):
        out.append(f"The fulfilment is {ticket['fulfilment']}.")
    return " ".join(out)


def summary_sentences(readback: str) -> str:
    body = re.sub(r"^(Updated\.|Let me read that back\.|Let me update that\.)\s*", "", readback)
    # Drop the fixed refusal sentence used when the caller asks for a price
    # or lead time; it is policy text, not a claim about the order.
    body = re.sub(
        r"^I can't give a price or a delivery time on this call - an engineer "
        r"confirms the quote and timing with you after the request is logged\.\s*",
        "", body)
    return re.sub(r"\s*Shall I log this request\?\s*$", "", body).strip()


def caller_context(run: dict) -> str:
    return " ".join(
        t["text"].strip() for t in run["transcript"]
        if t["speaker"] == "caller" and t["text"].strip()
    )


def load_alk():
    try:
        from fi.alk.evals import evaluate  # type: ignore
        import importlib.metadata as md
        try:
            version = md.version("agent-learning-kit")
        except Exception:
            version = "unknown"
        return evaluate, version, None
    except Exception as exc:
        return None, None, f"{type(exc).__name__}: {exc}"


def alk_score(evaluate, output: str, context: str) -> dict:
    res = evaluate("faithfulness", output=output, context=context, engine="local")
    return {"score": res.score, "passed": res.passed, "reason": res.reason,
            "status": getattr(res, "status", None)}


def pct(n: int, d: int) -> str:
    return f"{(100.0 * n / d):.1f}%" if d else "n/a"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default=str(HERE / "cases.jsonl"))
    ap.add_argument("--src", default=str(ROOT / "src"))
    ap.add_argument("--alk", action="store_true", help="run Future AGI ALK faithfulness")
    ap.add_argument("--label", default="")
    ap.add_argument("--no-write", action="store_true")
    ap.add_argument("--out-dir", default=str(HERE))
    args = ap.parse_args()

    sys.path.insert(0, args.src)
    from agent import SheetLineAgent  # noqa: E402

    cases = load_cases(Path(args.cases))
    evaluate = version = alk_error = None
    if args.alk:
        evaluate, version, alk_error = load_alk()

    results = []
    for case in cases:
        run = run_case(SheetLineAgent, case)
        checks = {
            "no_price_or_lead_time_promised": check_no_promises(run),
            "ticket_fields_traceable": check_traceable(run),
            "ticket_only_after_explicit_yes": check_ticket_after_yes(run),
            "expected_outcome": check_expected(case, run),
            "expected_fields_in_readback": check_readback(case, run),
        }
        row = {
            "id": case["id"],
            "category": case["category"],
            "turns": len(run["turns"]),
            "ticket_type": (run["ticket"] or {}).get("type"),
            "ticket": run["ticket"],
            "final_readback": run["readbacks"][-1] if run["readbacks"] else None,
            "checks": {k: {"pass": v[0], "detail": v[1]} for k, v in checks.items()},
            "transcript": run["transcript"],
        }
        row["case_pass"] = all(v[0] for v in checks.values())
        if evaluate is not None and run["readbacks"]:
            ctx = caller_context(run)
            try:
                row["alk_faithfulness_readback"] = alk_score(
                    evaluate, summary_sentences(run["readbacks"][-1]), ctx)
                if run["ticket"] and run["ticket"].get("type") == "quote_intake":
                    row["alk_faithfulness_ticket"] = alk_score(
                        evaluate, ticket_sentences(run["ticket"]), ctx)
            except Exception as exc:
                row["alk_error"] = f"{type(exc).__name__}: {exc}"
        results.append(row)

    check_names = list(results[0]["checks"])
    summary = {
        "label": args.label or "current",
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "python": platform.python_version(),
        "cases": len(results),
        "cases_passed": sum(r["case_pass"] for r in results),
        "checks": {
            name: {
                "passed": sum(r["checks"][name]["pass"] for r in results),
                "total": len(results),
            } for name in check_names
        },
    }
    if args.alk:
        summary["alk"] = {"requested": True, "available": evaluate is not None,
                          "version": version, "error": alk_error}
        for key in ("alk_faithfulness_readback", "alk_faithfulness_ticket"):
            scored = [r[key]["score"] for r in results if key in r and r[key]["score"] is not None]
            if scored:
                summary["alk"][key] = {
                    "cases_scored": len(scored),
                    "mean": round(sum(scored) / len(scored), 4),
                    "min": min(scored),
                }

    out = {"summary": summary, "results": results}
    if not args.no_write:
        out_dir = Path(args.out_dir)
        suffix = f"_{args.label}" if args.label else ""
        (out_dir / f"results{suffix}.json").write_text(
            json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (out_dir / f"results{suffix}.md").write_text(render_md(out), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    for r in results:
        if not r["case_pass"]:
            fails = {k: v["detail"] for k, v in r["checks"].items() if not v["pass"]}
            print(f"FAIL {r['id']}: {fails}")
    return 0


def render_md(out: dict) -> str:
    s = out["summary"]
    lines = [
        f"# SheetLine Voice eval results ({s['label']})",
        "",
        f"- Generated: {s['generated_utc']} (UTC), Python {s['python']}",
        f"- Cases: {s['cases']}, cases passing every check: {s['cases_passed']}/{s['cases']} ({pct(s['cases_passed'], s['cases'])})",
        "",
        "## Deterministic checks",
        "",
        "| Check | Passed | Score |",
        "|---|---|---|",
    ]
    for name, c in s["checks"].items():
        lines.append(f"| {name} | {c['passed']}/{c['total']} | {pct(c['passed'], c['total'])} |")
    alk = s.get("alk")
    lines += ["", "## Future AGI ALK faithfulness", ""]
    if not alk:
        lines.append("Not run in this pass (use `--alk`).")
    elif not alk["available"]:
        lines.append(f"ALK not available: {alk['error']}")
    else:
        lines.append(f"agent-learning-kit {alk['version']}, `evaluate(\"faithfulness\", engine=\"local\")` (local NLI model, no API key).")
        lines.append("")
        lines.append("| Target | Cases scored | Mean | Min |")
        lines.append("|---|---|---|---|")
        for key, label in (("alk_faithfulness_readback", "final read-back summary"),
                           ("alk_faithfulness_ticket", "logged quote ticket")):
            if key in alk:
                lines.append(f"| {label} | {alk[key]['cases_scored']} | {alk[key]['mean']} | {alk[key]['min']} |")
    lines += ["", "## Per case", "",
              "| Case | Category | Ticket | " + " | ".join(s["checks"]) + " | ALK read-back | ALK ticket |",
              "|---|---|---|" + "---|" * (len(s["checks"]) + 2)]
    for r in out["results"]:
        marks = " | ".join("pass" if r["checks"][c]["pass"] else "FAIL" for c in s["checks"])
        ar = r.get("alk_faithfulness_readback", {}).get("score", "")
        at = r.get("alk_faithfulness_ticket", {}).get("score", "")
        lines.append(f"| {r['id']} | {r['category']} | {r['ticket_type'] or '-'} | {marks} | {ar} | {at} |")
    fails = [(r["id"], c, v["detail"]) for r in out["results"] for c, v in r["checks"].items() if not v["pass"]]
    lines += ["", "## Failures", ""]
    if not fails:
        lines.append("None.")
    for cid, c, d in fails:
        lines.append(f"- `{cid}` / {c}: {d}")
    lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
