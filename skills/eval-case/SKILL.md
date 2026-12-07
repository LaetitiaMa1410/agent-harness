---
name: eval-case
description: Create or update an eval case under evals/cases/ that measures how well the harness delivers a feature (input issue, acceptance checks, scoring). Use when adding a benchmark feature or when the optimizer needs a regression case.
---
# Write an eval case

Format: see `evals/README.md` in the agent-harness repo.

```
evals/cases/<case-id>/
  issue.md          # the input exactly as a human would file it (no hints about the solution)
  acceptance.yaml   # machine-readable checks + rubric
```

## Steps
1. **Issue:** copy the real request. Add only context a human would add. Don't leak file names or a design.
2. **Checks** in `acceptance.yaml`:
   - `command` checks: shell commands that must exit 0 (tests, lint, `terraform validate`).
   - `grep` checks: required or forbidden patterns in the diff (for example an auth dependency present, no literal webhook URL).
   - `rubric` items: reviewer-judged criteria mapped to `AC-n`, each with `weight`.
3. **Budgets:** `max_turns`, `max_files_changed` and `allowed_paths` limit the agent run.
4. Keep the case **deterministic**: no live Azure, gateway or mail. External calls are mocked or run in dry-run mode.
5. Version: bump `version` in `acceptance.yaml` when checks change. Scores are only comparable within one version.
