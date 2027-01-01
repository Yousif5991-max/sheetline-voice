"""Optional Future AGI (traceAI) tracing for SheetLine Voice.

Tracing is OFF by default. The conversation core, the simulator and the
tests stay standard-library only; nothing here is imported eagerly by
agent.py unless a span is opened, and every failure degrades to a no-op.

Enable export to Future AGI Observe:

    pip install -r requirements-tracing.txt
    export SHEETLINE_TRACING=1
    export FI_API_KEY=...      # from the Future AGI dashboard (Keys)
    export FI_SECRET_KEY=...
    python3 src/simulator.py --demo

If SHEETLINE_TRACING is unset, or the keys are missing, or
fi-instrumentation-otel is not installed, every span is a no-op and the
agent behaves exactly as before.

Local trace file (no account or keys needed, still needs the
fi-instrumentation-otel / OpenTelemetry packages):

    SHEETLINE_TRACE_FILE=evals/trace_demo.jsonl python3 src/simulator.py --demo

writes every finished span as one JSON line (name, ids, parent, timing,
attributes) so a full run can be inspected step by step offline.

Span tree for one call:
    sheetline.call                      (one phone call / simulator run)
      sheetline.turn                    (one caller utterance -> one reply)
        sheetline.slot_extraction       (slots before -> after)
        sheetline.state_transition      (mode / confirmation changes)
        sheetline.confirmation          (yes / no / correction at read-back)
        sheetline.ticket_write          (ticket created or appended to log)
        sheetline.handoff               (caller asked for a person)

Privacy: by default caller text and slot values are NOT exported, only
their lengths and the slot names. Set SHEETLINE_TRACE_CONTENT=1 to include
the transcript text (fine for the scripted demo calls, which contain no
real caller data). Phone numbers from the Relay setup (from/to) are never
recorded.
"""

from __future__ import annotations

import atexit
import json
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path

_TRUTHY = ("1", "true", "yes", "on")

_lock = threading.Lock()
_state: dict = {"initialized": False, "tracer": None, "provider": None, "mode": "off"}


def _truthy(value) -> bool:
    return str(value or "").strip().lower() in _TRUTHY


def _load_dotenv(path: Path) -> None:
    """Minimal .env reader (stdlib). Existing environment variables win."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


class _JsonlSpanExporter:
    """Writes finished spans to a local JSONL file (offline inspection)."""

    def __init__(self, path: str):
        self.path = Path(path)
        if self.path.parent and str(self.path.parent) not in ("", "."):
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def export(self, spans):
        from opentelemetry.sdk.trace.export import SpanExportResult

        try:
            with self.path.open("a", encoding="utf-8") as fh:
                for span in spans:
                    ctx = span.get_span_context()
                    parent = span.parent
                    fh.write(json.dumps({
                        "name": span.name,
                        "trace_id": format(ctx.trace_id, "032x"),
                        "span_id": format(ctx.span_id, "016x"),
                        "parent_span_id": format(parent.span_id, "016x") if parent else None,
                        "start_unix_ns": span.start_time,
                        "end_unix_ns": span.end_time,
                        "duration_ms": round((span.end_time - span.start_time) / 1e6, 3)
                        if span.end_time and span.start_time else None,
                        "status": span.status.status_code.name,
                        "attributes": dict(span.attributes or {}),
                    }, ensure_ascii=False, default=str) + "\n")
            return SpanExportResult.SUCCESS
        except Exception:
            return SpanExportResult.FAILURE

    def shutdown(self):
        return None

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return True


def _init() -> None:
    with _lock:
        if _state["initialized"]:
            return
        _state["initialized"] = True
        if _truthy(os.environ.get("SHEETLINE_LOAD_DOTENV", "1")):
            _load_dotenv(Path.cwd() / ".env")
            _load_dotenv(Path(__file__).resolve().parent.parent / ".env")

        want_remote = _truthy(os.environ.get("SHEETLINE_TRACING"))
        trace_file = (os.environ.get("SHEETLINE_TRACE_FILE") or "").strip()
        if not want_remote and not trace_file:
            _state["mode"] = "off"
            return
        has_keys = bool((os.environ.get("FI_API_KEY") or "").strip()) and bool(
            (os.environ.get("FI_SECRET_KEY") or "").strip()
        )
        if want_remote and not has_keys and not trace_file:
            _state["mode"] = "off (SHEETLINE_TRACING set but FI_API_KEY/FI_SECRET_KEY missing)"
            return
        try:
            from fi_instrumentation import register
            from fi_instrumentation.fi_types import ProjectType
        except Exception:
            _state["mode"] = "off (fi-instrumentation-otel not installed)"
            return
        try:
            project = os.environ.get("SHEETLINE_FI_PROJECT", "sheetline-voice")
            kwargs: dict = {"project_name": project, "project_type": ProjectType.OBSERVE,
                            "verbose": False}
            modes = []
            if trace_file:
                # Local file only unless remote export is also requested with keys.
                exporter = _JsonlSpanExporter(trace_file)
                if want_remote and has_keys:
                    from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
                    from fi_instrumentation import HTTPSpanExporter

                    remote = HTTPSpanExporter()

                    class _Both(SpanExporter):
                        def export(self, spans):
                            exporter.export(spans)
                            return remote.export(spans)

                        def shutdown(self):
                            exporter.shutdown()
                            remote.shutdown()

                        def force_flush(self, timeout_millis: int = 30000) -> bool:
                            return True

                    kwargs["span_exporter"] = _Both()
                    modes += ["future-agi", "file"]
                else:
                    kwargs["span_exporter"] = exporter
                    modes.append("file")
            else:
                modes.append("future-agi")
            provider = register(**kwargs)
            _state["provider"] = provider
            _state["tracer"] = provider.get_tracer("sheetline-voice")
            _state["mode"] = "on (" + ", ".join(modes) + ")"
            atexit.register(shutdown)
        except Exception as exc:  # never break a call because tracing failed
            _state["tracer"] = None
            _state["mode"] = f"off (tracing setup failed: {type(exc).__name__})"


def enabled() -> bool:
    if not _state["initialized"]:
        _init()
    return _state["tracer"] is not None


def mode() -> str:
    if not _state["initialized"]:
        _init()
    return _state["mode"]


def include_content() -> bool:
    return _truthy(os.environ.get("SHEETLINE_TRACE_CONTENT"))


def _clean(attrs: dict | None) -> dict:
    out = {}
    for key, value in (attrs or {}).items():
        if value is None:
            continue
        if isinstance(value, (bool, int, float, str)):
            out[key] = value
        elif isinstance(value, (list, tuple)) and all(isinstance(v, (str, int, float, bool)) for v in value):
            out[key] = list(value)
        else:
            out[key] = json.dumps(value, ensure_ascii=False, default=str)
    return out


class _NoopSpan:
    def set(self, **attrs) -> None:
        return None


class _Span:
    def __init__(self, span):
        self._span = span

    def set(self, **attrs) -> None:
        try:
            self._span.set_attributes(_clean(attrs))
        except Exception:
            pass


@contextmanager
def span(name: str, kind: str = "CHAIN", **attrs):
    """Open a span. No-op when tracing is disabled or unavailable."""
    if not enabled():
        yield _NoopSpan()
        return
    tracer = _state["tracer"]
    base = {"gen_ai.span.kind": kind}
    base.update(attrs)
    try:
        cm = tracer.start_as_current_span(name)
        otel_span = cm.__enter__()
    except Exception:
        yield _NoopSpan()
        return
    wrapper = _Span(otel_span)
    wrapper.set(**base)
    try:
        yield wrapper
    except BaseException as exc:
        try:
            from opentelemetry.trace import Status, StatusCode

            otel_span.record_exception(exc)
            otel_span.set_status(Status(StatusCode.ERROR))
        except Exception:
            pass
        cm.__exit__(type(exc), exc, exc.__traceback__)
        raise
    else:
        cm.__exit__(None, None, None)


_calls: dict = {}


def start_call(call_key: str, **attrs) -> None:
    """Open the root span for one phone call (Relay session) or simulator run."""
    if not enabled():
        return
    try:
        cm = _state["tracer"].start_as_current_span("sheetline.call")
        otel_span = cm.__enter__()
        wrapper = _Span(otel_span)
        wrapper.set(**{"gen_ai.span.kind": "AGENT", "sheetline.call_key": call_key, **attrs})
        _calls[call_key] = (cm, wrapper, time.time())
    except Exception:
        pass


def end_call(call_key: str, **attrs) -> None:
    entry = _calls.pop(call_key, None)
    if entry is None:
        return
    cm, wrapper, started = entry
    wrapper.set(**{"sheetline.call_duration_ms": round((time.time() - started) * 1000, 3), **attrs})
    try:
        cm.__exit__(None, None, None)
    except Exception:
        pass
    flush()


def flush() -> None:
    provider = _state.get("provider")
    if provider is None:
        return
    try:
        provider.force_flush()
    except Exception:
        pass


def shutdown() -> None:
    provider = _state.get("provider")
    if provider is None:
        return
    for key in list(_calls):
        end_call(key)
    try:
        provider.shutdown()
    except Exception:
        pass
