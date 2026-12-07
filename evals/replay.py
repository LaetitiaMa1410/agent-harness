#!/usr/bin/env python3
"""Replay eval: re-score every eval case against its recorded reference diff (evals/golden/*.yaml).

Harness changes (agents, skills, eval rules) must not turn a previously passing check red.

Usage:
  python3 <agent-harness>/evals/replay.py [--repo PATH ...] [--json OUT] [--baseline REF]

--repo PATH     repo whose evals/cases + evals/golden are replayed (repeatable). Default: AGENT_REPO_ROOT or
                the current directory. With several repos, results are keyed "<repo-dir>/<case>".
--baseline REF  also replays each repo's cases at REF (e.g. origin/main, via a temporary git worktree) with
                this harness's checker and fails if a check that passed there fails now (regression). Checks
                that disappear are reported as "removed" so a human sees weakened evals. Needs full git history.
Command checks run against the repo's current tree; pattern/run checks use the golden base...head diff.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check  # noqa: E402

ROOT = check.ROOT


def replay(root: Path = ROOT, cases_root: Path | None = None) -> dict:
    """{case: {"note": str, "checks": {name: status}, "details": {name: detail}}}

    `root` is the git repo with the golden commits; `cases_root` (default `root`) holds evals/cases and
    evals/golden (a baseline worktree)."""
    src = cases_root or root
    out = {}
    for g in sorted((src / "evals" / "golden").glob("*.yaml")):
        ref = yaml.safe_load(g.read_text())
        acc = src / "evals" / "cases" / ref["case"] / "acceptance.yaml"
        if not acc.is_file():
            continue
        spec = yaml.safe_load(acc.read_text())
        rng = f"{ref['base']}...{ref['head']}"
        changed = check.git("diff", "--name-only", rng, cwd=root).split()
        added = check.added_lines(check.git("diff", "--unified=0", rng, cwd=root))
        rows = check.evaluate(spec, changed, added, ref.get("final", False), cwd=root)
        out[ref["case"]] = {"note": ref.get("note", ""), "version": spec.get("version"),
                            "checks": {n: s for s, _, n, _ in rows},
                            "blocker": {n: b for _, b, n, _ in rows},
                            "details": {n: d for _, _, n, d in rows}}
    return out


def baseline(ref: str, root: Path = ROOT) -> dict:
    """The repo's cases at `ref`, scored with this harness's checker."""
    with tempfile.TemporaryDirectory() as tmp:
        wt = Path(tmp) / "base"
        subprocess.run(["git", "worktree", "add", "-q", "--detach", str(wt), ref], cwd=root, check=True)
        try:
            return replay(root, cases_root=wt)
        finally:
            subprocess.run(["git", "worktree", "remove", "--force", str(wt)], cwd=root, check=False)


def replay_all(repos: list[Path], base_ref: str | None) -> tuple[dict, dict | None]:
    cur, base = {}, ({} if base_ref else None)
    for r in repos:
        prefix = f"{r.name}/" if len(repos) > 1 else ""
        cur.update({prefix + k: v for k, v in replay(r).items()})
        if base_ref:
            base.update({prefix + k: v for k, v in baseline(base_ref, r).items()})
    return cur, base


def compare(base: dict, cur: dict) -> tuple[list[str], list[str], list[str]]:
    """(regressions, fixed, removed) as 'case/check' strings."""
    reg, fixed, removed = [], [], []
    for case, b in base.items():
        c = cur.get(case, {"checks": {}})["checks"]
        for name, status in b["checks"].items():
            now = c.get(name)
            if now is None:
                removed.append(f"{case}/{name}")
            elif status == "PASS" and now in ("FAIL", "PENDING"):
                reg.append(f"{case}/{name}")
            elif status == "FAIL" and now == "PASS":
                fixed.append(f"{case}/{name}")
    return reg, fixed, removed


def markdown(cur: dict, cmp: tuple | None) -> str:
    icon = {"PASS": "✅", "FAIL": "❌", "SKIP": "⏭️", "PENDING": "⏳", "WARN": "⚠️"}
    md = ["## Replay eval (golden reference diffs)", ""]
    for case, r in cur.items():
        fails = [n for n, s in r["checks"].items() if s == "FAIL"]
        md.append(f"- **{case}** v{r['version']}: {sum(s == 'PASS' for s in r['checks'].values())}/"
                  f"{sum(s in ('PASS', 'FAIL') for s in r['checks'].values())} passed"
                  + (f" · failing: {', '.join(f'{icon['FAIL']} {n} ({r['details'][n]})' for n in fails)}" if fails else "")
                  + (f" · _{r['note']}_" if r["note"] else ""))
    if cmp:
        reg, fixed, removed = cmp
        md += ["", f"vs. baseline: {len(reg)} regressions, {len(fixed)} fixed, {len(removed)} removed"]
        md += [f"- ❌ regression: {x}" for x in reg] + [f"- ✅ fixed: {x}" for x in fixed]
        md += [f"- ⚠️ removed (human check: is the eval weakened?): {x}" for x in removed]
    return "\n".join(md)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", action="append", type=Path, help="repo to replay (repeatable)")
    ap.add_argument("--json", help="write results as JSON")
    ap.add_argument("--baseline", help="git ref whose harness is the baseline, e.g. origin/main")
    a = ap.parse_args(argv)

    repos = [r.resolve() for r in a.repo] if a.repo else [ROOT]
    cur, base = replay_all(repos, a.baseline)
    cmp = compare(base, cur) if base is not None else None
    if a.json:
        Path(a.json).write_text(json.dumps(cur, indent=2))
    md = markdown(cur, cmp)
    print(md)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a") as f:
            f.write(md + "\n")
    return 1 if cmp and cmp[0] else 0


if __name__ == "__main__":
    sys.exit(main())
