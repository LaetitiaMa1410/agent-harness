import tempfile
import unittest
from pathlib import Path

import conftest  # noqa: F401  isolated AGENT_REPO_ROOT (also under plain unittest)
import run_agent as ra


class ParseTasks(unittest.TestCase):
    def test_headings_and_bullets_inside_tasks_section_only(self):
        md = ("## Goal\n### T9: not a task\n## Tasks\n### T1: Data model\ntext\n- **T2** Pool job: warn\n"
              "### T1: duplicate\n## Open questions\n### T3: ignored\n")
        self.assertEqual(ra.parse_tasks(md), [("T1", "Data model"), ("T2", "Pool job: warn")])

    def test_no_tasks_section(self):
        self.assertEqual(ra.parse_tasks("## Tasks\n_To be filled by the planner._\n"), [])


class Guards(unittest.TestCase):
    def test_protected_harness_files_and_max_files(self):
        errors = ra.check_paths([".github/skills/x/SKILL.md", "evals/x", "jobs/group-pool/pool.py"])
        self.assertEqual(len(errors), 2)
        self.assertIn("AGENT_MAX_FILES", ra.check_paths([f"jobs/f{i}.py" for i in range(ra.MAX_FILES + 1)])[0])

    def test_planner_scratch_files_are_removed_not_fatal(self):
        changed = ["docs/specs/a.md", "docs/specs/a.md.new", "notes.txt", "admin/app.py"]
        specs, scratch, other = ra.split_planner_changes(changed, {"docs/specs/a.md.new", "notes.txt"})
        self.assertEqual((specs, scratch, other), (["docs/specs/a.md"], ["docs/specs/a.md.new", "notes.txt"],
                                                   ["admin/app.py"]))
        self.assertTrue(ra.is_scratch("jobs/pool.py.bak"))
        self.assertFalse(ra.is_scratch("jobs/test_new.py"))

    def test_tasks_are_stacked(self):
        self.assertEqual(ra.stack_base(2, "T1"), "agent/issue-2-spec")
        self.assertEqual(ra.stack_base(2, "T3"), "agent/issue-2-t2")

    def test_security_paths(self):
        self.assertTrue(ra.needs_security(["docs/x.md", "infra/main.tf"]))
        self.assertFalse(ra.needs_security(["docs/budget-limits.md"]))

    def test_repo_config_overrides_defaults_and_rejects_unknown_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(ra.load_config(root), ra.DEFAULTS)
            (root / ".github").mkdir()
            (root / ra.CONFIG_FILE).write_text("security_paths: [admin/, gateway.yaml]\nmax_files: 20\n")
            cfg = ra.load_config(root)
            self.assertEqual((cfg["security_paths"], cfg["max_files"]), (["admin/", "gateway.yaml"], 20))
            self.assertEqual(cfg["protected"], ra.DEFAULTS["protected"])
            (root / ra.CONFIG_FILE).write_text("secruity_paths: [admin/]\n")
            with self.assertRaises(ValueError):
                ra.load_config(root)

    def test_cli_denies_beat_allows_and_tokens_are_hidden(self):
        req = ra.AgentRequest("dev", "p", ra.ROOT, ra.PROFILES["dev"]["allow"],
                              ra.DENY_ALWAYS + ra.PROFILES["dev"]["deny"])
        cmd = ra.copilot_cmd(req)
        self.assertIn("--no-ask-user", cmd)
        self.assertEqual(cmd[cmd.index("--agent") + 1], "agent-harness:dev")
        denies = [cmd[i + 1] for i, c in enumerate(cmd) if c == "--deny-tool"]
        self.assertIn("shell(git push)", denies)
        self.assertFalse([d for d in denies if d.startswith("write(")])  # would block every write
        self.assertIn("GITHUB_TOKEN", cmd[cmd.index("--secret-env-vars"):])

    def test_eval_case_lookup_by_spec(self):
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp) / "evals/cases/c1"
            case.mkdir(parents=True)
            (case / "acceptance.yaml").write_text("id: c1\nspec: docs/specs/feature-a.md\n")
            self.assertEqual(ra.eval_case_for("docs/specs/feature-a.md", Path(tmp)), "c1")
            self.assertIsNone(ra.eval_case_for("docs/specs/other.md", Path(tmp)))

    def test_optimizer_may_change_harness_files_only(self):
        ok = ["AGENTS.md", ".github/instructions/x.instructions.md", ".github/skills/x/SKILL.md",
              "evals/cases/budget-warning-per-pool/acceptance.yaml", "evals/README.md"]
        self.assertEqual(ra.check_harness_paths(ok), [])
        for bad in ["admin/app.py", ".github/workflows/ci.yml", "runner/run_agent.py",
                    "evals/replay.py", "evals/golden/budget-warning-per-pool.yaml"]:
            self.assertTrue(ra.check_harness_paths([bad]), bad)
        self.assertTrue(ra.check_harness_paths([f"evals/cases/c{i}/acceptance.yaml" for i in range(9)]))

    def test_optimizer_replay_targets_consumer_repos_in_harness_repo(self):
        import os
        from unittest import mock
        self.assertEqual(ra.replay_args("origin/main"), ["--baseline", "origin/main"])
        with mock.patch.dict(os.environ, {"AGENT_REPLAY_REPOS": "/r/a /r/b"}):
            self.assertEqual(ra.replay_args("origin/main"), ["--repo=/r/a", "--repo=/r/b"])

    def test_optimizer_must_not_remove_acceptance_checks(self):
        path = "evals/cases/c/acceptance.yaml"
        old = {path: "checks:\n  command:\n    - {name: a, run: x}\n  diff_must_contain:\n    - {name: b, pattern: y}\n"}
        loosened = {path: "checks:\n  command:\n    - {name: a, run: x2}\n  diff_must_contain:\n    - {name: b, pattern: z}\n"}
        dropped = {path: "checks:\n  command:\n    - {name: a, run: x}\n"}
        self.assertEqual(ra.removed_checks(old, loosened), [])
        self.assertEqual(ra.removed_checks(old, dropped), ["c/b"])
        self.assertEqual(ra.removed_checks(old, {}), ["c/a", "c/b"])


if __name__ == "__main__":
    unittest.main()
