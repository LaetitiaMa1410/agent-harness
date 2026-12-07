import json

import run_agent as ra
import telemetry as t


def span(name, parent=None, **attrs):
    return {"type": "span", "name": name, "traceId": "a" * 32, "spanId": "b" * 16, "parentSpanId": parent,
            "startTime": [1, 0], "endTime": [2, 0], "attributes": attrs}


def test_custom_agent_root_is_tagged_and_trimmed():
    spans = [span("invoke_agent planner", **{"gen_ai.system_instructions": "x" * 9000,
                                             "gen_ai.output.messages": json.dumps([{"role": "assistant", "parts": [{"type": "text", "content": "done"}]}])}),
             span("chat gpt", parent="b" * 16, **{"gen_ai.input.messages": "big"})]
    rows = t.normalize(spans, "planner", "p" * 10000, "", {"harness.outcome": "ok"})
    root, chat = rows
    assert t.root(rows) is root
    assert root["attributes"]["gen_ai.agent.id"] == root["attributes"]["gen_ai.agent.name"] == "rb-harness-planner"
    assert root["attributes"]["harness.outcome"] == "ok"
    assert "gen_ai.system_instructions" not in root["attributes"]
    assert len(root["attributes"]["gen_ai.input.messages"]) < 8192
    assert "done" in root["attributes"]["gen_ai.output.messages"]
    assert "gen_ai.input.messages" not in chat["attributes"] and "harness.outcome" not in chat["attributes"]


def test_record_falls_back_without_cli_spans(tmp_path):
    rows = t.record("dev", tmp_path / "missing.jsonl", "p", "o", {"harness.task": "", "harness.outcome": "guard"},
                    1, 2, False, tmp_path)
    assert len(rows) == 1 and t.root(rows)
    assert rows[0]["attributes"]["gen_ai.agent.id"] == "rb-harness-dev"
    assert "harness.task" not in rows[0]["attributes"]  # empty values are dropped
    assert (tmp_path / "dev-spans.jsonl").is_file()


def test_outcome_blames_the_last_call_only():
    ok, bad = {"ok": True}, {"ok": False}
    assert ra.outcome(ok, False, ra.GuardError("x")) == "ok"
    assert ra.outcome(ok, True, ra.GuardError("x")) == "guard"
    assert ra.outcome(ok, True, RuntimeError("x")) == "error"
    assert ra.outcome(bad, True, ra.GuardError("x")) == "agent_error"
    assert ra.findings("BLOCKER a\nMINOR b\nMINOR c") == {"harness.findings.blocker": 1, "harness.findings.major": 0,
                                                          "harness.findings.minor": 2}
