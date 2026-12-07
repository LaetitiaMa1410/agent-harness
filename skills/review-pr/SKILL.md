---
name: review-pr
description: Review the current diff or PR against its spec, the reviewer core checklist and the repo's review-checklist skill. Used by the reviewer agent.
---
# Review a PR

1. Find the related spec in `docs/specs/` and the task (`Tn`) the change implements.
2. Go through the reviewer core checklist and, if present, the repo's `review-checklist` skill.
3. If the diff touches authz, secrets, identity, gateway or network config, also list the questions for the **security** agent.
4. Output findings as `BLOCKER`, `MAJOR` or `MINOR` with file:line and a suggested fix, then a verdict: `approve` / `request changes`.
