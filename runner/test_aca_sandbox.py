import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import conftest  # noqa: F401  isolated AGENT_REPO_ROOT (also under plain unittest)
import aca_sandbox as aca
import run_agent as ra


class EgressPolicy(unittest.TestCase):
    def test_default_deny_and_token_only_via_secret_ref(self):
        p = aca.egress_policy_dict("copilot-token")
        self.assertEqual(p["defaultAction"], "Deny")
        self.assertNotIn("*", [r["pattern"] for r in p["hostRules"]])
        for rule in p["rules"]:
            self.assertIn(rule["match"]["host"], aca.INJECT_HOSTS)
            ref = rule["action"]["headers"][0]["valueRef"]
            self.assertEqual(ref, {"secretRef": {"secretId": "copilot-token", "secretKey": "token",
                                                 "format": "Bearer {value}"}})

    def test_no_injection_rules_in_token_in_env_fallback(self):
        self.assertEqual(aca.egress_policy_dict(None)["rules"], [])


class SandboxInputs(unittest.TestCase):
    def test_env_file_carries_placeholder_and_git_identity(self):
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(["git", "init", "-q", d], check=True)
            subprocess.run(["git", "-C", d, "config", "user.name", "agent-run[bot]"], check=True)
            env = aca.env_file(Path(d), aca.PLACEHOLDER_TOKEN)
        self.assertIn(f"COPILOT_GITHUB_TOKEN={aca.PLACEHOLDER_TOKEN}\n", env)
        self.assertIn("GIT_AUTHOR_NAME='agent-run[bot]'\n", env)

    def test_run_script_runs_same_cli_and_exports_commits_and_changes(self):
        req = ra.AgentRequest("dev", "do T1", Path(aca.REPO), ["write"], ra.DENY_ALWAYS)
        script = aca.run_script(ra.copilot_cmd(req))
        self.assertIn("copilot -p 'do T1' --agent agent-harness:dev", script)
        self.assertIn('git bundle create /work/out/out.bundle "$start..HEAD"', script)
        self.assertIn("git diff --cached --binary HEAD", script)


class BackendSelection(unittest.TestCase):
    def test_actions_alias_and_lazy_aca(self):
        self.assertIs(ra.BACKENDS["actions"], ra.LocalBackend)
        os.environ.pop("SANDBOX_GROUP", None)
        with self.assertRaisesRegex(RuntimeError, "SANDBOX_GROUP"):
            aca.Config.from_env()


if __name__ == "__main__":
    unittest.main()
