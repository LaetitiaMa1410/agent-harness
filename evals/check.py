#!/usr/bin/env python3
"""Check a PR diff against an eval case (evals/cases/<id>/acceptance.yaml) of the repo in the current
directory (or AGENT_REPO_ROOT).

Usage:
  python3 <agent-harness>/evals/check.py --base origin/main [--case ID | --pr-body-file F] [--final]

Case selection: --case, else the `Eval-Case: <id>` line in the PR body. No case -> exit 0.

Per check type:
  run.forbidden_paths / run.max_files_changed  -> FAIL (blocker)
  run.allowed_paths                            -> WARN for files outside
  checks.command                               -> PASS / FAIL / SKIP (tool missing, exit 127)
  checks.diff_must_contain                     -> PASS / PENDING (a feature spans several task PRs;
                                                  --final turns PENDING into FAIL)
  checks.diff_must_not_contain                 -> PASS / FAIL
  rubric                                       -> listed only; judged by the reviewer agent or a human
Pattern checks look at *added* lines. Without `files:`, docs/, evals/ and *.md are excluded (they quote forbidden words).
Exit 1 if any check with `blocker: true` (or a run guard) fails.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

# The repo under test (its evals/cases/), not this harness checkout.
ROOT = Path(os.environ.get("AGENT_REPO_ROOT") or os.getcwd()).resolve()
CASES = ROOT / "evals" / "cases"


def git(*args: str, cwd: Path | None = None) -> str:
    return subprocess.run(["git", *args], cwd=cwd or ROOT, capture_output=True, text=True, check=True).stdout


def added_lines(diff: str) -> dict[str, list[str]]:
    """Map file -> added lines from a unified diff."""
    out: dict[str, list[str]] = {}
    cur = None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            cur = None if line[4:] == "/dev/null" else line[4:].removeprefix("b/")
            if cur:
                out.setdefault(cur, [])
        elif cur and line.startswith("+") and not line.startswith("+++"):
            out[cur].append(line[1:])
    return out


def in_scope(path: str, files) -> bool:
    if files is None:
        return not (path.startswith(("docs/", "evals/")) or path.endswith(".md"))
    return any(path == f or path.startswith(f) for f in ([files] if isinstance(files, str) else files))


def matches(check: dict, added: dict[str, list[str]]) -> list[str]:
    rx = re.compile(check["pattern"])
    return [f"{p}: {l.strip()[:80]}" for p, ls in added.items() if in_scope(p, check.get("files"))
            for l in ls if rx.search(l)]


def select_case(case: str | None, body: str) -> str | None:
    if case:
        return case
    m = re.search(r"^Eval-Case:\s*([\w.-]+)\s*$", body or "", re.M)
    return m.group(1) if m else None


def evaluate(spec: dict, changed: list[str], added: dict[str, list[str]], final: bool, run_cmds=True,
             cwd: Path | None = None):
    """Return rows of (status, blocker, name, detail)."""
    rows = []
    run = spec.get("run", {})
    bad = [f for f in changed if any(f.startswith(p) for p in run.get("forbidden_paths", []))]
    rows.append(("FAIL" if bad else "PASS", True, "forbidden-paths", ", ".join(bad)))
    allowed = run.get("allowed_paths")
    if allowed:
        out = [f for f in changed if not any(f.startswith(p) for p in allowed)]
        rows.append(("WARN" if out else "PASS", False, "allowed-paths", ", ".join(out)))
    if "max_files_changed" in run:
        n, mx = len(changed), run["max_files_changed"]
        rows.append(("FAIL" if n > mx else "PASS", True, "max-files-changed", f"{n}/{mx}"))

    checks = spec.get("checks", {})
    for c in checks.get("command", []):
        if not run_cmds:
            continue
        p = subprocess.run(c["run"], shell=True, cwd=cwd or ROOT, capture_output=True, text=True, timeout=600)
        status = "PASS" if p.returncode == 0 else "SKIP" if p.returncode == 127 else "FAIL"
        rows.append((status, c.get("blocker", False), c["name"], (p.stderr or p.stdout).strip()[-200:]))
    for c in checks.get("diff_must_contain", []):
        hit = matches(c, added)
        rows.append(("PASS" if hit else "FAIL" if final else "PENDING", c.get("blocker", False), c["name"], ""))
    for c in checks.get("diff_must_not_contain", []):
        hit = matches(c, added)
        rows.append(("FAIL" if hit else "PASS", c.get("blocker", False), c["name"], "; ".join(hit[:3])))
    return rows


def report(case: str, spec: dict, rows) -> tuple[str, bool]:
    failed = any(s == "FAIL" and b for s, b, _, _ in rows)
    scored = [r for r in rows if r[0] in ("PASS", "FAIL")]
    icon = {"PASS": "✅", "FAIL": "❌", "SKIP": "⏭️", "PENDING": "⏳", "WARN": "⚠️"}
    md = [f"## Eval `{case}` v{spec.get('version')}: "
          f"{sum(r[0] == 'PASS' for r in scored)}/{len(scored)} passed" + (" · **blocked**" if failed else ""),
          "", "| | Check | Blocker | Detail |", "|---|---|---|---|"]
    md += [f"| {icon[s]} {s} | {n} | {'yes' if b else ''} | {d.replace('|', '/').replace(chr(10), ' ')[:300]} |" for s, b, n, d in rows]
    if spec.get("rubric"):
        md += ["", "Rubric (reviewer/human): " + ", ".join(r["ac"] for r in spec["rubric"])]
    for lim in spec.get("known_limitations", []):
        md.append(f"\n> Known limitation: {lim}")
    return "\n".join(md), failed


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--head", default="HEAD")
    ap.add_argument("--case")
    ap.add_argument("--pr-body-file")
    ap.add_argument("--final", action="store_true", help="whole feature merged: PENDING counts as FAIL")
    a = ap.parse_args(argv)

    body = Path(a.pr_body_file).read_text() if a.pr_body_file else os.environ.get("PR_BODY", "")
    case = select_case(a.case, body)
    if not case:
        print("No eval case for this change (add 'Eval-Case: <id>' to the PR body). Skipping.")
        return 0
    acc = CASES / case / "acceptance.yaml"
    if not acc.is_file():
        print(f"::error::unknown eval case {case}")
        return 1
    spec = yaml.safe_load(acc.read_text())
    changed = git("diff", "--name-only", f"{a.base}...{a.head}").split()
    added = added_lines(git("diff", "--unified=0", f"{a.base}...{a.head}"))
    md, failed = report(case, spec, evaluate(spec, changed, added, a.final))
    print(md)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a") as f:
            f.write(md + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
