import json
import shutil
import tempfile
import unittest
from pathlib import Path

import lint_harness


class LintTest(unittest.TestCase):
    def test_plugin_repo_is_clean(self):
        self.assertEqual(lint_harness.lint(lint_harness.HARNESS_ROOT), [])

    def test_broken_plugin_agent_and_version_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for d in ("agents", "skills"):
                shutil.copytree(lint_harness.HARNESS_ROOT / d, root / d)
            manifest = json.loads((lint_harness.HARNESS_ROOT / "plugin.json").read_text())
            (root / "plugin.json").write_text(json.dumps({**manifest, "version": "v1"}))
            (root / "agents/dev.agent.md").write_text("no frontmatter\n")
            shutil.rmtree(root / "skills/review-pr")
            errors = lint_harness.lint(root)
        self.assertIn("agents/dev.agent.md: missing or invalid YAML frontmatter", errors)
        self.assertIn("plugin.json: version 'v1' is not X.Y.Z", errors)
        self.assertIn("runner skill 'review-pr' has no skills/review-pr/SKILL.md", errors)

    def test_consumer_repo_shadowing_and_prompts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".github/agents").mkdir(parents=True)
            (root / ".github/prompts").mkdir()
            (root / ".github/skills/review-checklist").mkdir(parents=True)
            (root / ".github/skills/review-checklist/SKILL.md").write_text("---\nname: review-checklist\ndescription: x\n---\n")
            (root / ".github/agents/dev.agent.md").write_text("---\nname: dev\ndescription: x\ntools: [read]\n---\n")
            (root / ".github/prompts/a.prompt.md").write_text("---\ndescription: x\nagent: agent-harness:reviewer\n---\n")
            (root / ".github/prompts/b.prompt.md").write_text("---\ndescription: x\nagent: nobody\n---\n")
            errors = lint_harness.lint(root)
        self.assertEqual(errors, [".github/agents/dev.agent.md: shadows the plugin agent 'dev'; remove it",
                                  ".github/prompts/b.prompt.md: unknown agent 'nobody'"])


if __name__ == "__main__":
    unittest.main()
