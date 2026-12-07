#!/usr/bin/env python3
"""Harness lint: agent, skill, prompt and instruction files load as the Copilot CLI expects.

Catches what a harness edit (human or harness-optimizer) can silently break: missing or invalid
frontmatter, an agent name that doesn't match its file, a prompt pointing at an unknown agent,
an agent the runner uses that doesn't exist, an invalid plugin manifest, or an eval case pointing at a
missing spec.

Two layouts:
  plugin repo (agent-harness, has plugin.json): agents/, skills/, templates/
  consumer repo (anything else): .github/agents (optional), .github/skills, .github/prompts,
                                 .github/instructions, evals/cases

Usage: python3 <agent-harness>/evals/lint_harness.py [ROOT]   (default: AGENT_REPO_ROOT or cwd)
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import yaml

HARNESS_ROOT = Path(__file__).resolve().parent.parent
ROOT = Path(os.environ.get("AGENT_REPO_ROOT") or os.getcwd()).resolve()
RUNNER_AGENTS = ("planner", "dev", "reviewer", "security", "harness-optimizer")
RUNNER_SKILLS = ("plan-feature", "review-pr", "improve-harness", "write-spec")


def frontmatter(path: Path) -> dict | None:
    m = re.match(r"^---\n(.*?)\n---\n", path.read_text(), re.S)
    try:
        return yaml.safe_load(m.group(1)) if m else None
    except yaml.YAMLError:
        return None


def lint(root: Path = ROOT) -> list[str]:
    errors: list[str] = []
    plugin = (root / "plugin.json").is_file()
    agents_dir, skills_dir = (root / "agents", root / "skills") if plugin else \
        (root / ".github" / "agents", root / ".github" / "skills")

    def rel(p: Path) -> str:
        return str(p.relative_to(root))

    def need(path: Path, *keys: str) -> dict:
        fm = frontmatter(path)
        if not isinstance(fm, dict):
            errors.append(f"{rel(path)}: missing or invalid YAML frontmatter")
            return {}
        errors.extend(f"{rel(path)}: frontmatter needs '{k}'" for k in keys if not fm.get(k))
        return fm

    agents = {}
    for p in sorted(agents_dir.glob("*.agent.md")):
        fm = need(p, "name", "description", "tools")
        agents[p.name.removesuffix(".agent.md")] = fm
        if fm.get("name") and fm["name"] != p.name.removesuffix(".agent.md"):
            errors.append(f"{rel(p)}: name '{fm['name']}' doesn't match the file name")
        if fm and not isinstance(fm.get("tools"), list):
            errors.append(f"{rel(p)}: 'tools' must be a list")
    skills = set()
    for d in sorted(p for p in skills_dir.iterdir() if p.is_dir()) if skills_dir.is_dir() else []:
        if not (d / "SKILL.md").is_file():
            errors.append(f"{rel(d)}: missing SKILL.md")
        elif (fm := need(d / "SKILL.md", "name", "description")).get("name") not in (None, d.name):
            errors.append(f"{rel(d / 'SKILL.md')}: name '{fm['name']}' doesn't match the directory")
        else:
            skills.add(d.name)

    if plugin:
        try:
            manifest = json.loads((root / "plugin.json").read_text())
        except json.JSONDecodeError as e:
            return errors + [f"plugin.json: invalid JSON ({e})"]
        for k in ("name", "version", "description"):
            if not manifest.get(k):
                errors.append(f"plugin.json: needs '{k}'")
        if not re.fullmatch(r"\d+\.\d+\.\d+", str(manifest.get("version", ""))):
            errors.append(f"plugin.json: version '{manifest.get('version')}' is not X.Y.Z")
        for k in ("agents", "skills"):
            if not (root / str(manifest.get(k, ""))).is_dir():
                errors.append(f"plugin.json: '{k}' must point at a directory")
        errors.extend(f"runner agent '{a}' has no agents/{a}.agent.md" for a in RUNNER_AGENTS if a not in agents)
        errors.extend(f"runner skill '{s}' has no skills/{s}/SKILL.md" for s in RUNNER_SKILLS if s not in skills)
        return errors

    # Consumer repo: repo-local agents must not shadow the plugin's roles (the runner calls agent-harness:<role>,
    # but a human running `--agent dev` would get a stale copy).
    errors.extend(f"{rel(agents_dir / (a + '.agent.md'))}: shadows the plugin agent '{a}'; remove it"
                  for a in RUNNER_AGENTS if a in agents)
    plugin_agents = {p.name.removesuffix(".agent.md") for p in (HARNESS_ROOT / "agents").glob("*.agent.md")}
    for p in sorted((root / ".github" / "prompts").glob("*.prompt.md")):
        a = need(p, "description").get("agent")
        if a and a not in agents and a.removeprefix("agent-harness:") not in plugin_agents:
            errors.append(f"{rel(p)}: unknown agent '{a}'")
    for p in sorted((root / ".github" / "instructions").glob("*.instructions.md")):
        need(p, "applyTo")
    for acc in sorted((root / "evals" / "cases").glob("*/acceptance.yaml")):
        spec = (yaml.safe_load(acc.read_text()) or {}).get("spec")
        if spec and not (root / spec).is_file():
            errors.append(f"{rel(acc)}: spec {spec} not found")
    return errors


if __name__ == "__main__":
    errs = lint(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT)
    print("\n".join(f"::error::{e}" for e in errs) or "harness lint: ok")
    sys.exit(1 if errs else 0)
