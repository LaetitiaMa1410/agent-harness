---
name: plan-feature
description: Turn an issue into a spec with acceptance criteria and tasks (docs/specs/<name>.md). Used by the planner agent.
---
# Plan a feature

1. Use the `write-spec` skill and the spec template (`.github/ISSUE_TEMPLATE/feature-spec.md` in the repo, else `templates/feature-spec.md` of this plugin).
2. Read `AGENTS.md` and every domain skill the feature touches.
3. Write `docs/specs/<kebab-name>.md` with numbered ACs, non-goals, a design sketch, tasks `T1…Tn` (files, covered ACs, test) and open questions.
4. Mark tasks needing security review with `needs: security`.

Don't write code.
