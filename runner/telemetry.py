"""Agent telemetry for Foundry (Phase 3, see HARNESS.md "Observability").

The Copilot CLI writes OpenTelemetry GenAI spans to a JSONL file
(COPILOT_OTEL_FILE_EXPORTER_PATH), in both backends, so sandbox egress stays closed.
After each agent call the runner:

1. keeps the GenAI spans (`invoke_agent` root, `chat <model>`, `execute_tool <tool>`),
2. sets the registered External Agent id (`gen_ai.agent.id = rb-harness-<role>`) and the
   `harness.*` attributes (backend, version, issue/PR/task, outcome, guard violation, …),
3. trims message content so it stays valid JSON within App Insights' 8 KB property limit,
4. exports the spans with their original ids to App Insights (Azure Monitor exporter).

Foundry matches the spans to the External Agents by `gen_ai.agent.id` and runs trace evals on them.
Without APPLICATIONINSIGHTS_CONNECTION_STRING nothing is exported (Phase 1/2 runs are unchanged).
The OpenTelemetry/Azure Monitor packages are imported lazily (runner/requirements-obs.txt).
"""
from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

AGENT_ID_PREFIX = os.environ.get("HARNESS_AGENT_ID_PREFIX", "rb-harness-")  # Foundry External Agent ids
ROLES = ("planner", "dev", "reviewer", "security", "harness-optimizer")
KEEP_PREFIXES = ("invoke_agent", "chat", "execute_tool")
MAX_TEXT = 6000      # per message text; App Insights truncates properties at 8192 chars
MAX_TOOL_TEXT = 2000
DROP_ATTRS = {"gen_ai.system_instructions", "github.copilot.context.skills",
              "github.copilot.context.mcp_server_names", "enduser.pseudo.id"}


def agent_id(role: str) -> str:
    return AGENT_ID_PREFIX + role


def harness_version() -> str:
    """HARNESS_VERSION (set by the runner image and the reusable workflows, e.g. v1.0.0), else the latest
    vX.Y.Z tag of this harness checkout plus distance, or the commit if no tag is reachable."""
    import subprocess

    if v := os.environ.get("HARNESS_VERSION"):
        return v
    p = subprocess.run(["git", "describe", "--tags", "--match", "v[0-9]*", "--always"],
                       cwd=Path(__file__).resolve().parent, capture_output=True, text=True)
    return p.stdout.strip() or "unknown"


def load_spans(path: Path) -> list[dict]:
    if not path or not Path(path).is_file():
        return []
    spans = []
    for line in Path(path).read_text(errors="replace").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if row.get("type") == "span" and row.get("name", "").startswith(KEEP_PREFIXES):
            spans.append(row)
    return spans


def _text(s: str, limit: int) -> str:
    return s if len(s) <= limit else s[: limit - 20] + "\n…[truncated]"


def messages(role: str, text: str, limit: int = MAX_TEXT) -> str:
    return json.dumps([{"role": role, "parts": [{"type": "text", "content": _text(text or "", limit)}]}])


def last_text(messages_json: str) -> str:
    """Last text part of a GenAI messages attribute (the agent's final answer)."""
    try:
        msgs = json.loads(messages_json)
    except (TypeError, json.JSONDecodeError):
        return ""
    texts = [p.get("content", "") for m in msgs for p in m.get("parts", []) if p.get("type") == "text"]
    return texts[-1] if texts else ""


def to_ns(t) -> int:
    return int(t[0]) * 1_000_000_000 + int(t[1]) if isinstance(t, (list, tuple)) else int(t)


def normalize(spans: list[dict], role: str, prompt: str, output: str, attrs: dict) -> list[dict]:
    """Tag the CLI spans for Foundry; returns rows in the CLI's JSON shape (ids kept)."""
    out = []
    for s in spans:
        a = {k: v for k, v in (s.get("attributes") or {}).items() if k not in DROP_ATTRS}
        # Foundry matches External Agents by id and shows the name, so both are the registered agent name.
        a["gen_ai.agent.id"] = a["gen_ai.agent.name"] = agent_id(role)
        a["harness.role"] = role
        a.setdefault("gen_ai.provider.name", "github")
        if is_root(s):
            a.update(attrs)
            # Our prompt is the user turn (the CLI's input also holds the whole system context).
            a["gen_ai.input.messages"] = messages("user", prompt)
            a["gen_ai.output.messages"] = messages("assistant", last_text(a.get("gen_ai.output.messages", "")) or output)
        elif s["name"].startswith("chat"):
            a.pop("gen_ai.input.messages", None)
            if "gen_ai.output.messages" in a:
                a["gen_ai.output.messages"] = messages("assistant", last_text(a["gen_ai.output.messages"]))
        else:
            for k in ("gen_ai.tool.call.arguments", "gen_ai.tool.call.result"):
                if isinstance(a.get(k), str):
                    a[k] = _text(a[k], MAX_TOOL_TEXT)
        out.append({**s, "attributes": a, "events": []})
    return out


def fallback_span(role: str, prompt: str, output: str, attrs: dict, start_ns: int, end_ns: int, ok: bool) -> dict:
    """`invoke_agent` span written by the runner when the CLI produced no OTel file."""
    return {
        "type": "span", "name": "invoke_agent", "kind": 0,
        "traceId": uuid.uuid4().hex, "spanId": uuid.uuid4().hex[:16],
        "startTime": start_ns, "endTime": end_ns, "status": {"code": 1 if ok else 2},
        "attributes": {"gen_ai.operation.name": "invoke_agent", "gen_ai.provider.name": "github",
                       "gen_ai.agent.id": agent_id(role), "gen_ai.agent.name": agent_id(role), "harness.role": role,
                       "gen_ai.input.messages": messages("user", prompt),
                       "gen_ai.output.messages": messages("assistant", output), **attrs},
        "resource": {"attributes": {"service.name": "github-copilot"}},
    }


def is_root(span: dict) -> bool:
    """The CLI names the root `invoke_agent` (builtin agent) or `invoke_agent <custom agent>`."""
    return span["name"].split(" ")[0] == "invoke_agent" and not span.get("parentSpanId")


def root(spans: list[dict]) -> dict | None:
    return next((s for s in spans if is_root(s)), None)


def _readable(rows: list[dict]):
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import Event, ReadableSpan
    from opentelemetry.sdk.util.instrumentation import InstrumentationScope
    from opentelemetry.trace import SpanContext, SpanKind, Status, StatusCode, TraceFlags

    scope = InstrumentationScope("rb-agent-harness")
    spans = []
    for r in rows:
        tid, sid = int(r["traceId"], 16), int(r["spanId"], 16)
        parent = SpanContext(tid, int(r["parentSpanId"], 16), True, TraceFlags(1)) if r.get("parentSpanId") else None
        res = dict((r.get("resource") or {}).get("attributes") or {})
        res["service.name"] = "rb-agent-harness"
        spans.append(ReadableSpan(
            name=r["name"], context=SpanContext(tid, sid, False, TraceFlags(1)), parent=parent,
            resource=Resource.create(res), attributes=r["attributes"],
            events=[Event(e["name"], e.get("attributes") or {}, to_ns(e["time"])) for e in r.get("events", [])],
            kind=SpanKind(r.get("kind", 0)), status=Status(StatusCode(r.get("status", {}).get("code", 0))),
            start_time=to_ns(r["startTime"]), end_time=to_ns(r["endTime"]), instrumentation_scope=scope))
    return spans


def export(rows: list[dict]) -> bool:
    """Send spans to App Insights; False (and a warning) if not configured or the export failed."""
    cs = os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING", "")
    if not cs or not rows:
        return False
    try:
        from azure.monitor.opentelemetry.exporter import AzureMonitorTraceExporter
        from opentelemetry import trace
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import SpanExportResult

        if not hasattr(trace.get_tracer_provider(), "resource"):  # the exporter reads the cloud role from it
            trace.set_tracer_provider(TracerProvider(resource=Resource.create({"service.name": "rb-agent-harness"})))
        exporter = AzureMonitorTraceExporter.from_connection_string(cs, disable_offline_storage=True)
        ok = exporter.export(_readable(rows)) == SpanExportResult.SUCCESS
        exporter.shutdown()
    except Exception as e:  # telemetry must never break an agent run
        print(f"::warning::telemetry export failed: {e}")
        return False
    if not ok:
        print("::warning::telemetry export was not accepted by App Insights")
    return ok


def record(role: str, otel_file: Path | None, prompt: str, output: str, attrs: dict,
           start_ns: int, end_ns: int, ok: bool, out_dir: Path) -> list[dict]:
    """Normalize (or synthesize) the spans of one agent call, keep them as artifact, export them."""
    attrs = {k: v for k, v in attrs.items() if v is not None and v != ""}
    rows = normalize(load_spans(otel_file), role, prompt, output, attrs) if otel_file else []
    if not root(rows):
        rows.append(fallback_span(role, prompt, output, attrs, start_ns, end_ns, ok))
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / f"{role}-spans.jsonl", "a") as f:
        f.writelines(json.dumps(r) + "\n" for r in rows)
    export(rows)
    return rows
