import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import setup_secrets as ss  # noqa: E402
from agent_jobs import JobError  # noqa: E402


class Setup(unittest.TestCase):
    def test_manifest_has_least_privilege_and_no_webhook(self):
        m = ss.manifest("bot", "http://localhost:8765/callback", "https://h")
        self.assertEqual(m["default_permissions"], {"contents": "write", "issues": "write",
                                                    "pull_requests": "write", "metadata": "read"})
        self.assertFalse(m["hook_attributes"]["active"])
        self.assertEqual((m["default_events"], m["public"]), ([], False))

    def test_merge_keeps_other_secrets_and_rejects_unknown(self):
        cur = [{"name": "github-app-id", "value": "1"}, {"name": "copilot-github-token", "value": "unset"}]
        self.assertEqual(ss.merged_secrets(cur, {"copilot-github-token": "p"}),
                         [{"name": "copilot-github-token", "value": "p"}, {"name": "github-app-id", "value": "1"}])
        with self.assertRaises(JobError):
            ss.merged_secrets(cur, {"other": "x"})

    def test_pat_must_be_fine_grained(self):
        self.assertEqual(ss.check_pat(" github_pat_abc "), "github_pat_abc")
        with self.assertRaises(JobError):
            ss.check_pat("ghp_classic")


if __name__ == "__main__":
    unittest.main()
