---
name: improve-harness
description: (Phase 3) Propose a harness improvement from eval insights (a harness:insights issue). Used by the harness-optimizer agent.
---
# Improve the harness

1. Summarize the red replay checks, guard violations and weak judge scores per agent.
2. For each one, name the harness root cause (unclear skill, wrong tool scope, vague agent instruction, missing template section). Ignore noise such as smoke runs or one-off infra errors.
3. Make the smallest change to harness files only (`agents/`, `skills/`, `templates/`, `evals/README.md`, `HARNESS.md`). Never touch `runner/`, workflows, `evals/*.py` or consumer repos.
4. Run the replay eval and the eval tests, then commit once with the reasoning in the commit body.
