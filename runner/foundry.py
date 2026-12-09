#!/usr/bin/env python3
"""Foundry side of the harness observability (Phase 3, see HARNESS.md "Observability").

Foundry only measures; it never runs the agents (they run with the Copilot CLI, locally or in
ACA Sandboxes). Subcommands:

  register   register the harness roles as External Agents (idempotent)
  insights   evaluate the agent traces of the last N days -> .agent-run/insights.{json,md}:
             - Foundry eval run (LLM judge: task adherence, intent resolution) over the
               `invoke_agent` traces, each item linked to its trace id
             - deterministic metrics per agent from App Insights (KQL): outcome, guard
               violations, duration, review findings
             - replay eval over evals/golden/ (eval rules that are red on merged reference work)
  issue      open (or comment on) the "Harness verbessern" issue from insights.md

Foundry's trace data source (`azure_ai_traces`, preview) currently fails in this project
("ACA session initiation failed"), so by default the traces are read via KQL and sent as
JSONL items; `--source traces` (or FOUNDRY_EVAL_SOURCE=traces) switches once it works.

Env: FOUNDRY_PROJECT_ENDPOINT, FOUNDRY_JUDGE_DEPLOYMENT, LOG_ANALYTICS_WORKSPACE,
FOUNDRY_EVAL_RUN_NAME (optional name of the Foundry eval run; default "harness <version> <time>").
Auth: DefaultAzureCredential and `az` (azure/login OIDC in Actions, az login locally).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from telemetry import AGENT_ID_PREFIX, agent_id, harness_version, last_text  # noqa: E402

HARNESS_ROOT = Path(__file__).resolve().parent.parent
ROOT = Path(os.environ.get("AGENT_REPO_ROOT") or os.getcwd()).resolve()
OUT = ROOT / ".agent-run"

AGENTS = {
    "planner": "Turns a GitHub issue into a spec with numbered acceptance criteria and tasks (docs/specs/).",
    "dev": "Implements one spec task with tests on its own branch and opens a stacked PR.",
    "reviewer": "Read-only PR review against the spec, the core checklist and the repo review-checklist skill.",
    "security": "Read-only security review for authz, identity roles, egress and secrets.",
    "harness-optimizer": "Proposes harness changes (agents, skills, templates) from eval insights.",
}
EVAL_NAME = f"{AGENT_ID_PREFIX}traces"
CRITERIA = ("task_adherence", "intent_resolution")
INSIGHTS_LABEL = "harness:insights"
LOW_SCORE = 3  # fallback if a judge returns no pass/fail: scores 1-5, below this is weak


def project():
    from azure.ai.projects import AIProjectClient
    from azure.identity import DefaultAzureCredential

    endpoint = os.environ.get("FOUNDRY_PROJECT_ENDPOINT")
    if not endpoint:
        raise SystemExit("FOUNDRY_PROJECT_ENDPOINT is not set")
    return AIProjectClient(endpoint=endpoint, credential=DefaultAzureCredential())


# --------------------------------------------------------------------------- register
def cmd_register(_a) -> int:
    from azure.ai.projects.models import ExternalAgentDefinition

    client = project()
    version = harness_version()
    for role, desc in AGENTS.items():
        name = agent_id(role)
        v = client.agents.create_version(
            agent_name=name, description=desc,
            definition=ExternalAgentDefinition(otel_agent_id=name),
            metadata={"harness": "rb-agent-harness", "role": role, "harness_version": version,
                      "runtime": "github-copilot-cli", "agent_file": f"agent-harness:agents/{role}.agent.md"})
        print(f"registered {name} (version {getattr(v, 'version', '?')})")
    return 0


# --------------------------------------------------------------------------- insights
ROOTS = (f'AppDependencies | where Name startswith "invoke_agent" '
         f'| extend agent=tostring(Properties["gen_ai.agent.id"]), outcome=tostring(Properties["harness.outcome"]), '
         f'command=tostring(Properties["harness.command"]) '
         f'| where agent startswith "{AGENT_ID_PREFIX}" and command != "smoke"')


def kql(query: str, days: int) -> list[dict]:
    import subprocess

    ws = os.environ.get("LOG_ANALYTICS_WORKSPACE")
    if not ws:
        raise SystemExit("LOG_ANALYTICS_WORKSPACE is not set")
    p = subprocess.run(["az", "monitor", "log-analytics", "query", "-w", ws, "--timespan", f"P{days}D",
                        "--analytics-query", " ".join(query.split()), "-o", "json"], capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError(f"KQL failed: {p.stderr[-500:]}")
    return json.loads(p.stdout or "[]")


def metrics(days: int) -> dict:
    per_agent = kql(ROOTS + """ | summarize runs=count(), ok=countif(outcome=="ok"), guard=countif(outcome=="guard"),
        agent_error=countif(outcome=="agent_error"), error=countif(outcome=="error"),
        p50_s=round(percentile(DurationMs, 50)/1000, 0), p90_s=round(percentile(DurationMs, 90)/1000, 0),
        blockers=sum(toint(Properties["harness.findings.blocker"])), majors=sum(toint(Properties["harness.findings.major"]))
        by agent | order by agent asc""", days)
    violations = kql(ROOTS + """ | where outcome in ("guard", "error")
        | summarize n=count(), last_run=max(TimeGenerated), trace=any(OperationId)
          by agent, violation=tostring(Properties["harness.guard_violation"]) | top 10 by n""", days)
    return {"per_agent": per_agent, "violations": violations}


def trace_items(days: int, limit: int) -> list[dict]:
    rows = kql(ROOTS + f""" | project trace_id=OperationId, agent, outcome, ts=TimeGenerated,
        msg_in=tostring(Properties["gen_ai.input.messages"]), msg_out=tostring(Properties["gen_ai.output.messages"])
        | order by ts desc | take {limit}""", days)
    return [{"query": last_text(r["msg_in"]), "response": last_text(r["msg_out"]), "agent": r["agent"],
             "trace_id": r["trace_id"], "outcome": r["outcome"]}
            for r in rows if last_text(r["msg_in"]) and last_text(r["msg_out"])]


def judge_eval(items: list[dict], source: str, days: int) -> dict:
    """One Foundry eval run with the builtin judges; returns per-agent averages + weak items."""
    deployment = os.environ.get("FOUNDRY_JUDGE_DEPLOYMENT", "gpt-6.2-sol")
    oai = project().get_openai_client()
    criteria = [{"type": "azure_ai_evaluator", "name": c, "evaluator_name": f"builtin.{c}",
                 "data_mapping": {"query": "{{item.query}}", "response": "{{item.response}}"},
                 "initialization_parameters": {"deployment_name": deployment}} for c in CRITERIA]
    name = EVAL_NAME + ("" if source == "traces" else "-jsonl")
    ev = next((e for e in oai.evals.list() if e.name == name), None)
    if not ev:
        cfg = ({"type": "azure_ai_source", "scenario": "traces_preview"} if source == "traces" else
               {"type": "custom", "include_sample_schema": False, "item_schema": {
                   "type": "object", "required": ["query", "response"],
                   "properties": {k: {"type": "string"} for k in ("query", "response", "agent", "trace_id", "outcome")}}})
        ev = oai.evals.create(name=name, data_source_config=cfg, testing_criteria=criteria)
    run_name = (os.environ.get("FOUNDRY_EVAL_RUN_NAME")
                or f"harness {harness_version()} {time.strftime('%Y-%m-%d %H:%M')}")
    ds = ({"type": "azure_ai_traces", "lookback_hours": days * 24, "max_traces": len(items) or 20}
          if source == "traces" else
          {"type": "jsonl", "source": {"type": "file_content", "content": [{"item": i} for i in items]}})
    run = oai.evals.runs.create(eval_id=ev.id, name=run_name, data_source=ds,
                                metadata={"harness_version": harness_version()})
    for _ in range(90):
        run = oai.evals.runs.retrieve(run_id=run.id, eval_id=ev.id)
        if run.status in ("completed", "failed", "canceled"):
            break
        time.sleep(20)
    out = {"eval_id": ev.id, "run_id": run.id, "status": run.status, "report_url": run.report_url,
           "error": getattr(run.error, "message", None) if run.error else None, "per_agent": {}, "weak": []}
    if run.status != "completed":
        return out
    scores: dict[str, dict[str, list[float]]] = {}
    for it in oai.evals.runs.output_items.list(run_id=run.id, eval_id=ev.id):
        item = it.datasource_item or {}
        for r in it.results:
            r = r if isinstance(r, dict) else r.model_dump()
            if r.get("score") is None:
                continue
            scores.setdefault(item.get("agent", "?"), {}).setdefault(r["name"], []).append(float(r["score"]))
            weak = r.get("passed") is False if r.get("passed") is not None else float(r["score"]) < LOW_SCORE
            if weak:
                out["weak"].append({"agent": item.get("agent"), "criterion": r["name"], "score": r["score"],
                                    "trace_id": item.get("trace_id"), "reason": str(r.get("reason") or "")[:300]})
    out["per_agent"] = {a: {c: round(sum(v) / len(v), 2) for c, v in cs.items()} for a, cs in scores.items()}
    return out


def replay() -> dict:
    import subprocess

    path = OUT / "replay.json"
    repos = [f"--repo={r}" for r in os.environ.get("AGENT_REPLAY_REPOS", "").split()]
    subprocess.run([sys.executable, str(HARNESS_ROOT / "evals" / "replay.py"), *repos, "--json", str(path)],
                   cwd=ROOT, capture_output=True, text=True)
    return json.loads(path.read_text()) if path.is_file() else {}


def candidates(ins: dict) -> list[str]:
    c = []
    for case, r in (ins.get("replay") or {}).items():
        for n, st in r["checks"].items():
            if st == "FAIL":
                c.append(f"Eval rule `{n}` of case `{case}` is red on the merged reference "
                         f"({r['details'][n] or 'no match'}): the consumer repo must fix the rule or its scope "
                         "(the optimizer doesn't edit consumer evals); check whether an agent/skill caused it.")
    for r in ins["metrics"]["violations"]:
        c.append(f"{r['agent']} hit '{(r['violation'] or '')[:120]}' {r['n']}x: tighten its prompt/agent file "
                 "so the guard is not needed.")
    for w in (ins.get("judge") or {}).get("weak", [])[:5]:
        c.append(f"{w['agent']} scored {w['criterion']}={w['score']} (trace {w['trace_id']}): check its prompt/skill.")
    return c


def insights_md(ins: dict) -> str:
    md = [f"## Harness insights · `{ins['harness_version']}` · last {ins['days']} days", "",
          "### Runs per agent (App Insights)", "",
          "| Agent | Runs | ok | guard | agent error | error | p50 s | p90 s | review blockers/majors |",
          "|---|---|---|---|---|---|---|---|---|"]
    md += [f"| {r['agent']} | {r['runs']} | {r['ok']} | {r['guard']} | {r['agent_error']} | {r['error']} | "
           f"{r['p50_s']} | {r['p90_s']} | {r['blockers'] or 0}/{r['majors'] or 0} |"
           for r in ins["metrics"]["per_agent"]] or ["| no runs | | | | | | | | |"]
    if v := ins["metrics"]["violations"]:
        md += ["", "### Guard violations and errors", ""]
        md += [f"- {r['n']}x **{r['agent']}**: {r['violation'] or '(no message)'} (trace `{r['trace']}`)" for r in v]
    j = ins.get("judge") or {}
    md += ["", "### Foundry eval (LLM judge)", ""]
    if j.get("status") == "completed":
        md += [f"[Report in Foundry]({j['report_url']}) · run `{j['run_id']}`", "",
               "| Agent | " + " | ".join(CRITERIA) + " |", "|---|" + "---|" * len(CRITERIA)]
        md += [f"| {a} | " + " | ".join(str(c.get(k, "–")) for k in CRITERIA) + " |" for a, c in j["per_agent"].items()]
        md += [""] + [f"- weak: {w['agent']} · {w['criterion']}={w['score']} · trace `{w['trace_id']}`" for w in j["weak"][:10]]
    else:
        md.append(f"not available: {j.get('status') or 'skipped'} {j.get('error') or ''}".strip())
    md += ["", "### Replay eval (golden reference diffs)", ""]
    for case, r in (ins.get("replay") or {}).items():
        fails = [f"`{n}` ({r['details'][n] or 'no match'})" for n, st in r["checks"].items() if st == "FAIL"]
        md.append(f"- **{case}**: " + (", ".join(fails) + " red on merged reference work" if fails else "all green")
                  + (f". {r['note']}" if r.get("note") else ""))
    md += ["", "### Candidates for the optimizer", ""]
    md += [f"- {c}" for c in ins["candidates"]] or ["- none"]
    return "\n".join(md)


def cmd_insights(a) -> int:
    OUT.mkdir(exist_ok=True)
    ins = {"harness_version": harness_version(), "days": a.days, "metrics": metrics(a.days), "replay": replay()}
    try:
        items = trace_items(a.days, a.max_traces)
        ins["judge"] = judge_eval(items, a.source, a.days) if items or a.source == "traces" else {"status": "no traces"}
    except Exception as e:  # the deterministic part is still useful without the judge
        ins["judge"] = {"status": "failed", "error": str(e)[:300]}
    ins["candidates"] = candidates(ins)
    (OUT / "insights.json").write_text(json.dumps(ins, indent=2, default=str))
    md = insights_md(ins)
    (OUT / "insights.md").write_text(md)
    print(md)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a") as f:
            f.write(md + "\n")
    return 0


def cmd_issue(a) -> int:
    """Open the optimizer issue, or comment on the open one (one at a time). Prints the number."""
    import subprocess

    def gh(*args: str) -> str:
        return subprocess.run(["gh", *args], capture_output=True, text=True, check=True).stdout.strip()

    ins = json.loads((OUT / "insights.json").read_text())
    if not ins["candidates"] and not a.force:
        print("no candidates; no issue")
        return 0
    body = (OUT / "insights.md").read_text() + (
        "\n\n---\nThe harness optimizer changes only harness files (agents/, skills/, templates/, "
        "evals/README.md, HARNESS.md) in one PR. The replay eval must not regress; a human merges, "
        "then the next harness release (`vX.Y.Z`) is tagged.")
    subprocess.run(["gh", "label", "create", INSIGHTS_LABEL, "--color", "5319e7", "--force",
                    "--description", "Harness optimizer input"], capture_output=True)
    existing = json.loads(gh("issue", "list", "--label", INSIGHTS_LABEL, "--state", "open", "--json", "number"))
    if existing:
        n = existing[0]["number"]
        gh("issue", "comment", str(n), "--body", body)
    else:
        url = gh("issue", "create", "--title", f"Harness verbessern ({ins['harness_version']})",
                 "--label", INSIGHTS_LABEL, "--body", body)
        n = int(url.rstrip("/").rsplit("/", 1)[-1])
    print(n)
    if path := os.environ.get("GITHUB_OUTPUT"):
        with open(path, "a") as f:
            f.write(f"issue={n}\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("register")
    i = sub.add_parser("insights")
    i.add_argument("--days", type=int, default=7)
    i.add_argument("--max-traces", type=int, default=30)
    i.add_argument("--source", choices=("jsonl", "traces"), default=os.environ.get("FOUNDRY_EVAL_SOURCE", "jsonl"))
    o = sub.add_parser("issue")
    o.add_argument("--force", action="store_true", help="open the issue even without candidates")
    a = ap.parse_args(argv)
    return {"register": cmd_register, "insights": cmd_insights, "issue": cmd_issue}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
