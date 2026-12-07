import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agent_jobs as aj  # noqa: E402

JOB = "/subscriptions/s/resourceGroups/rg/providers/Microsoft.App/jobs/agent-jobs-runner"
REPO = "LaetitiaMa1410/claude-apps-gateway-azure"
TEMPLATE = {"containers": [{
    "name": "runner", "image": "acr.io/agent-harness-runner:v1.0.0", "command": ["python3", "job.py"],
    "resources": {"cpu": 2, "memory": "4Gi"}, "probes": [],
    "env": [{"name": "COPILOT_GITHUB_TOKEN", "secretRef": "copilot-github-token"},
            {"name": "JOB_REPO", "value": "stale"}]}]}


class FakeArm:
    def __init__(self, secrets=None):
        self.calls = []
        self.secrets = secrets or {"github-app-id": "1", "github-app-private-key": "pem"}

    def call(self, method, path, body=None):
        self.calls.append((method, path, body))
        if path.endswith("/listSecrets"):
            return {"value": [{"name": k, "value": v} for k, v in self.secrets.items()]}
        if path.endswith("/start"):
            return {"id": f"{JOB}/executions/agent-jobs-runner-abc", "name": "agent-jobs-runner-abc"}
        if "/executions/" in path and method == "GET":
            return {"id": f"{JOB}/executions/x", "properties": {
                "status": "Succeeded", "template": {"containers": [{"name": "runner", "env": [
                    {"name": "COPILOT_GITHUB_TOKEN", "secretRef": "s"}, {"name": "JOB_REPO", "value": REPO},
                    {"name": "JOB_ISSUE", "value": "12"}, {"name": "HARNESS_VERSION", "value": "v1.1.0"}]}]}}}
        if method == "GET":
            return {"properties": {"template": TEMPLATE}}
        return {}


class FakeGitHub:
    def __init__(self):
        self.calls = []

    def call(self, method, path, repo, body=None):
        self.calls.append((method, path, repo, body))
        if path.endswith("/issues"):
            return {"number": 12, "html_url": f"https://github.com/{repo}/issues/12"}
        return [{"number": 30, "html_url": "u30", "title": "t", "state": "open", "head": {"ref": "agent/issue-12-t1"}},
                {"number": 31, "html_url": "u31", "title": "x", "state": "open", "head": {"ref": "agent/issue-120-t1"}},
                {"number": 32, "html_url": "u32", "title": "y", "state": "closed", "merged_at": "d",
                 "head": {"ref": "agent/issue-12-t2"}}]


def service(**kw):
    s = aj.Settings(job_id=JOB, runner_repo="acr.io/agent-harness-runner", **kw)
    return aj.AgentJobs(s, arm=FakeArm(), github=FakeGitHub())


class Validation(unittest.TestCase):
    def test_allowlist_is_case_insensitive_and_strict(self):
        allowed = frozenset({REPO.lower()})
        self.assertEqual(aj.check_repo(REPO.upper(), allowed), REPO.upper())
        for bad in ("LaetitiaMa1410/agent-harness", "a/b/c", "../x", ""):
            with self.assertRaises(aj.JobError):
                aj.check_repo(bad, allowed)

    def test_versions(self):
        self.assertEqual(aj.normalize_version("1.1.0"), "v1.1.0")
        self.assertEqual(aj.normalize_version("v1"), "v1")
        self.assertEqual(aj.normalize_version("v1.1.0-rc.1"), "v1.1.0-rc.1")
        for bad in ("latest", "v1.1.0;rm", "1.2.3.4", ""):
            with self.assertRaises(aj.JobError):
                aj.normalize_version(bad)

    def test_settings_from_env(self):
        s = aj.Settings.from_env({"AGENT_JOB_ID": JOB + "/", "AGENT_RUNNER_REPO": "r",
                                  "AGENT_ALLOWED_REPOS": "a/b, C/D", "AGENT_HARNESS_VERSION": "1.2.0"})
        self.assertEqual((s.job_id, s.default_version, s.allowed_repos), (JOB, "v1.2.0", frozenset({"a/b", "c/d"})))
        self.assertEqual(s.requested_by, "LaetitiaMa1410")
        with self.assertRaises(aj.JobError):
            aj.Settings.from_env({})

    def test_job_id_and_task(self):
        with self.assertRaises(aj.JobError):
            aj.check_job_id("../executions")
        with self.assertRaises(aj.JobError):
            aj.check_task("   ")


class Template(unittest.TestCase):
    def test_pins_image_keeps_secret_refs_and_overrides_env(self):
        t = aj.start_template(TEMPLATE, "acr.io/agent-harness-runner:v1.1.0", {"JOB_REPO": REPO, "JOB_ISSUE": "12"})
        c = t["containers"][0]
        self.assertEqual(c["image"], "acr.io/agent-harness-runner:v1.1.0")
        self.assertEqual((c["command"], c["resources"]), (["python3", "job.py"], {"cpu": 2, "memory": "4Gi"}))
        self.assertEqual(c["env"], [{"name": "COPILOT_GITHUB_TOKEN", "secretRef": "copilot-github-token"},
                                    {"name": "JOB_REPO", "value": REPO}, {"name": "JOB_ISSUE", "value": "12"}])
        self.assertNotIn("probes", c)
        self.assertEqual(TEMPLATE["containers"][0]["image"], "acr.io/agent-harness-runner:v1.0.0")  # not mutated

    def test_issue_title_is_first_line_truncated(self):
        i = aj.issue_for("x" * 100 + "\nmore", "alice", "v1.1.0")
        self.assertEqual(len(i["title"]), 80)
        self.assertIn("@alice", i["body"])


class Service(unittest.TestCase):
    def test_start_job_creates_issue_then_pinned_execution(self):
        svc = service()
        out = svc.start_job(REPO, "Fix the README typo")
        self.assertEqual((out["job_id"], out["issue"], out["harness_version"], out["requested_by"]),
                         ("agent-jobs-runner-abc", 12, "v1.1.0", "LaetitiaMa1410"))
        method, path, body = svc.arm.calls[-1]
        self.assertEqual((method, path), ("POST", f"{JOB}/start"))
        env = {e["name"]: e.get("value") for e in body["containers"][0]["env"]}
        self.assertEqual((env["JOB_REPO"], env["JOB_ISSUE"], env["JOB_REQUESTED_BY"]), (REPO, "12", "LaetitiaMa1410"))
        self.assertEqual(body["containers"][0]["image"], "acr.io/agent-harness-runner:v1.1.0")
        self.assertEqual(svc.gh.calls[0][:2], ("POST", f"/repos/{REPO}/issues"))

    def test_start_job_rejects_before_any_side_effect(self):
        svc = service()
        with self.assertRaises(aj.JobError):
            svc.start_job("evil/repo", "x")
        with self.assertRaises(aj.JobError):
            svc.start_job(REPO, "x", harness_version="latest")
        self.assertEqual((svc.arm.calls, svc.gh.calls), ([], []))

    def test_version_override(self):
        svc = service()
        self.assertEqual(svc.start_job(REPO, "x", "1.0.0")["harness_version"], "v1.0.0")

    def test_status_lists_only_this_issues_prs(self):
        out = service().get_status("agent-jobs-runner-abc")
        self.assertEqual((out["status"], out["issue"], out["harness_version"]), ("Succeeded", 12, "v1.1.0"))
        self.assertEqual([p["number"] for p in out["pull_requests"]], [30, 32])
        self.assertTrue(out["pull_requests"][1]["merged"])

    def test_cancel(self):
        svc = service()
        self.assertEqual(svc.cancel("agent-jobs-runner-abc")["status"], "Stopping")
        self.assertEqual(svc.arm.calls, [("POST", f"{JOB}/executions/agent-jobs-runner-abc/stop", None)])

    def test_app_credentials_missing(self):
        s = aj.Settings(job_id=JOB, runner_repo="r")
        svc = aj.AgentJobs(s, arm=FakeArm({"github-app-id": "unset", "github-app-private-key": "unset"}))
        with self.assertRaises(aj.JobError) as cm:
            svc.app_credentials()
        self.assertIn("setup_secrets", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
