# Changelog

## v1.0.0

First release as its own repo. Layer (a) of the harness from `LaetitiaMa1410/claude-apps-gateway-azure` at commit `41d576d9685f19bc9dc98fe7e259b0d6ca8eee4e` (`harness-v1.0`+), made generic:

- Copilot CLI plugin `agent-harness`: agents `planner`, `dev`, `tester`, `reviewer`, `security`, `harness-optimizer`; skills `write-spec`, `eval-case`, `plan-feature`, `review-pr`, `improve-harness` (the former prompts).
- `reviewer` and `security` keep a generic core and load the repo skills `review-checklist` and `security-focus`.
- Runner separates the harness root from the consumer repo; limits and paths come from `.github/agent-harness.yml`. Agents are called as `agent-harness:<role>`.
- `evals/replay.py`: `--repo` (repeatable) for replaying consumer cases from the harness repo; `--baseline` scores the base ref's cases with the current checker.
- `evals/lint_harness.py`: plugin layout and consumer layout (flags local agents that shadow the plugin).
- Runner image `<SANDBOX_ACR>/agent-harness-runner:vX.Y.Z` (+ `:v1`) with CLI and plugin preinstalled, built in ACR with `az acr build` (no local Docker).
- Reusable workflows `agent-run`, `agent-review`, `agent-image`; `harness-optimize` for this repo; `release`.
- Terraform modules `agent-sandbox` (with `extra_github_subjects`) and `agent-observability`.
