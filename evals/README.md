# Evals

Evals measure how well the **agent harness** (not a single model) delivers a feature end to end. The same case runs against different harness versions (`vX.Y.Z`), and the scores show whether a harness change helped.

The **scripts** ship with the harness (this directory). The **cases** and golden diffs live in each consumer repo, because they describe that repo's features. The scripts always run with the consumer repo as the working directory (`AGENT_REPO_ROOT` overrides it).

## Layout (consumer repo; scripts from the harness)
```
evals/
  README.md
  cases/<case-id>/
    issue.md          # input: the issue exactly as a human files it
    acceptance.yaml   # checks, rubric, run budget
  check.py            # harness: runs the checks against a diff (CI: ci.yml)
  golden/<case-id>.yaml  # merged reference work: base/head commits of the human-approved feature
  replay.py           # harness: every case against its golden diff; --baseline REF = CI gate; --repo DIR (repeatable)
  lint_harness.py     # harness: plugin layout (this repo) or consumer layout (shadowing, prompts, instructions, cases)
```

## acceptance.yaml
| Key | Meaning |
|---|---|
| `id`, `version` | Case id. Bump `version` when checks change; scores are only comparable within one version |
| `harness_min` | Oldest harness tag the case applies to |
| `run` | Budget: `max_turns`, `max_files_changed`, `allowed_paths`, `forbidden_paths` |
| `checks.command` | Shell commands that must exit 0 on the resulting branch |
| `checks.diff_must_contain` / `diff_must_not_contain` | Regexes over the added lines of the diff |
| `rubric` | Reviewer-judged items, each mapped to an `AC-n` with a `weight` |
| `known_limitations` | Gaps the checks can't cover yet (for example code without tests); reported with every result |

## Scoring
`score = 0.5 × (passed command/diff checks ÷ all) + 0.5 × (rubric points ÷ max)`. Any `blocker: true` check that fails sets the score to 0.

## Running
- **By hand:** give `issue.md` to `agent-harness:planner` (skill `plan-feature`), then `dev` per task, then `reviewer`.
- **Headless (Phase 1):** file `issue.md` as a GitHub issue and add the label `agent:run`. The task PRs carry `Eval-Case: <id>`, and `ci.yml` runs `evals/check.py` on each of them.
- **Checker:** run `python3 <harness>/evals/check.py --base origin/main --case <id>` in the consumer repo.
  - A task PR covers only part of a feature, so a `diff_must_contain` that doesn't match yet is reported as `PENDING`. Pass `--final` once the whole feature is merged.
  - Pattern checks without `files:` skip `docs/`, `evals/` and `*.md`.
  - A command that exits with 127 (tool missing) counts as `SKIP`.
  - The checker exits 1 on a failed blocker.
- **Not automated:** `run.max_turns` can't be enforced with the Copilot CLI. The runner caps time, AI credits, task count and files changed instead.
Phase 2 moves agent execution into ACA sandboxes (`--backend aca-sandbox`). Phase 3 feeds the results to `harness-optimizer`.

## Replay eval (Phase 3)
A check that is red on work humans already merged is a false alarm of the eval, not of the agent. `replay.py` runs each case's checks against the diff `base..head` from `golden/<case-id>.yaml` (with `final: true`, so `PENDING` counts as red). `--baseline origin/main` scores the cases as they are on `main` (temporary worktree) with the same checker and fails on regressions (green there, red here); removed checks are listed for a human. Consumers run this in CI as their harness gate, and `runner/foundry.py insights` turns red checks into optimizer candidates.

In this repo, `harness-optimize.yml` replays the cases of the consumer repos (`--repo` per checkout, `AGENT_REPLAY_REPOS`). Agents and skills don't change how a golden diff scores, so there it is a report, not a gate.

Rules: cases must be deterministic (no live Azure, gateway or mail; use dry-run or mocks). Never edit a case to make a harness pass. See the `eval-case` skill.
