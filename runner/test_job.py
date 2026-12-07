import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import conftest  # noqa: F401
import github_app
import job


def rsa_pem() -> tuple[str, object]:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    return pem, key.public_key()


class GitHubApp(unittest.TestCase):
    def test_jwt_is_rs256_short_lived_and_accepts_escaped_newlines(self):
        import jwt

        pem, pub = rsa_pem()
        token = github_app.app_jwt("123", pem.replace("\n", "\\n"), now=1_000_000)
        claims = jwt.decode(token, pub, algorithms=["RS256"], options={"verify_exp": False, "verify_iat": False})
        self.assertEqual(claims, {"iat": 999_940, "exp": 1_000_540, "iss": "123"})

    def test_installation_token_is_scoped_to_the_one_repo(self):
        calls = []

        def fake_api(method, path, token, body=None):
            calls.append((method, path, body))
            return {"id": 42} if method == "GET" else {"token": "ghs_x", "expires_at": "t"}

        with mock.patch.object(github_app, "api", fake_api), mock.patch.object(github_app, "app_jwt", lambda *a: "jwt"):
            tok = github_app.installation_token("1", "k", "octo/repo")
        self.assertEqual(tok["token"], "ghs_x")
        self.assertEqual(calls, [("GET", "/repos/octo/repo/installation", None),
                                 ("POST", "/app/installations/42/access_tokens", {"repositories": ["repo"]})])


class FakeApp:
    def __init__(self):
        self.n = 0

    def installation_token(self, app_id, key, repo):
        self.n += 1
        return {"token": f"ghs_{self.n}"}

    def bot_identity(self, app_id, key):
        return "bot[bot]", "1+bot[bot]@users.noreply.github.com"


ENV = {"JOB_REPO": "octo/repo", "JOB_ISSUE": "7", "JOB_REQUESTED_BY": "alice", "GITHUB_APP_ID": "1",
       "GITHUB_APP_PRIVATE_KEY": "pem", "COPILOT_GITHUB_TOKEN": "pat", "JOB_RUN_URL": "https://portal/x"}


class JobFlow(unittest.TestCase):
    def test_plan_then_each_task_with_fresh_token_and_no_app_key(self):
        cmds = []

        def run(cmd, cwd=None, env=None, check=False):
            cmds.append((cmd, env))
            if env and "plan" in cmd:
                Path(env["GITHUB_OUTPUT"]).write_text('tasks=["T1", "T2"]\nspec=docs/specs/x.md\n')
            return SimpleNamespace(returncode=0)

        rc = job.Job(dict(ENV), Path("/w"), run=run, app=FakeApp()).main()
        self.assertEqual(rc, 0)
        git = [c for c, e in cmds if c[0] == "git"]
        self.assertEqual(git[0][:3], ["git", "clone", "--quiet"])
        self.assertIn(["git", "remote", "set-url", "origin", "https://github.com/octo/repo.git"], git)
        steps = [(c[2:], e) for c, e in cmds if c[0] != "git"]
        self.assertEqual([s[:4] for s, _ in steps], [["plan", "--issue", "7", "--actor"],
                                                     ["dev", "--issue", "7", "--task"],
                                                     ["dev", "--issue", "7", "--task"]])
        self.assertEqual([s[-1] for s, _ in steps], ["alice", "T1", "T2"])
        tokens = [e["GITHUB_TOKEN"] for _, e in steps]
        self.assertEqual(len(set(tokens)), 3)  # fresh installation token per step
        for _, e in steps:
            self.assertEqual(e["AGENT_PR_TOKEN"], e["GITHUB_TOKEN"])
            self.assertEqual((e["GITHUB_REPOSITORY"], e["AGENT_RUN_URL"]), ("octo/repo", "https://portal/x"))
            self.assertFalse({"GITHUB_APP_ID", "GITHUB_APP_PRIVATE_KEY"} & set(e))

    def test_failed_step_stops_the_job(self):
        run = mock.Mock(return_value=SimpleNamespace(returncode=2))
        with self.assertRaises(SystemExit) as cm:
            job.Job(dict(ENV), Path("/w"), run=run, app=FakeApp()).main()
        self.assertIn("plan failed", str(cm.exception))

    def test_placeholder_secret_is_rejected(self):
        with self.assertRaises(SystemExit) as cm:
            job.Job({**ENV, "COPILOT_GITHUB_TOKEN": "unset"}, Path("/w"))
        self.assertIn("COPILOT_GITHUB_TOKEN", str(cm.exception))

    def test_parse_outputs(self):
        self.assertEqual(job.parse_outputs('tasks=["T1"]\nspec=a=b\n'), {"tasks": '["T1"]', "spec": "a=b"})
        self.assertEqual(json.loads(job.parse_outputs('tasks=["T1"]')["tasks"]), ["T1"])


if __name__ == "__main__":
    unittest.main()
