---
name: write-spec
description: Turn a feature request or issue into a reviewable spec with numbered acceptance criteria and small, independently testable tasks. Used by the planner agent. Generic, not repo-specific.
---
# Write a spec

Output: `docs/specs/<kebab-name>.md` following the spec template (`.github/ISSUE_TEMPLATE/feature-spec.md`, else `templates/feature-spec.md` of this plugin).

## Steps
1. **Understand:** read the issue, `AGENTS.md` and the domain skills it touches. List the files you expect to change.
2. **Clarify:** write open questions as a list. Don't guess on money, authz, data retention, or who receives notifications.
3. **Acceptance criteria:** numbered `AC-1…AC-n`, each observable and testable (Given/When/Then or a one-liner). Include negative cases (unauthorized, disabled, duplicate, boundary).
4. **Non-goals:** what is explicitly out of scope.
5. **Design sketch:** data model changes, config/env vars, affected components. Keep it to one paragraph per component.
6. **Tasks:** `T1…Tn`, one heading per task under `## Tasks`: `### T1: <title>`. The runner parses exactly this format. Keep it to **at most 5 tasks** (runner cap `AGENT_MAX_TASKS`); each task becomes one PR, so a task covers a change plus its tests. Each task:
   - fits in one PR and can be tested on its own,
   - names its files, the ACs it covers and the test that proves it,
   - is ordered by dependency (data → logic → side effects → UI → infra → docs).
7. **Risks and reviews:** mark tasks that need the **security** agent (authz, secrets, egress, Entra).

## Quality bar
- Every AC is covered by at least one task and one test.
- No task says "and also…": split it.
- No code in the spec beyond signatures or schema snippets.
