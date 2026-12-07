"""Core of the agent job service: start / inspect / cancel runner executions of the ACA job.

Used by mcp/server.py (MCP tools) and directly as a CLI:
  python mcp/agent_jobs.py start --repo LaetitiaMa1410/claude-apps-gateway-azure --task "Fix typo in README"
  python mcp/agent_jobs.py status <job_id>
  python mcp/agent_jobs.py cancel <job_id>

start_job creates a GitHub issue with the task (as agent-harness-bot), then starts one execution of the
ACA job (infra/terraform/modules/agent-jobs) with a pinned runner image. The execution runs runner/job.py:
spec -> one stacked PR per task. The job_id is the execution name; repo and issue are read back from the
execution, so the service keeps no state.

Settings (env; see mcp/README.md):
  AGENT_JOB_ID            ARM id of the job (terraform output mcp_settings)
  AGENT_RUNNER_REPO       <acr>/agent-harness-runner
  AGENT_HARNESS_VERSION   default image tag (pinned harness version), default v1.1.0
  AGENT_ALLOWED_REPOS     space/comma separated owner/name list, default LaetitiaMa1410/claude-apps-gateway-azure
  AGENT_REQUESTED_BY      default GitHub login recorded as requester (needs write access), default LaetitiaMa1410
Azure auth: DefaultAzureCredential (locally `az login`); needs "Container Apps Jobs Operator" on the job.
The GitHub App credentials are read from the job's secrets (listSecrets), never from local files.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "runner"))
import github_app  # noqa: E402

ARM = "https://management.azure.com"
API_VERSION = "2024-03-01"
DEFAULT_VERSION = "v1.1.0"
DEFAULT_ALLOWED = "LaetitiaMa1410/claude-apps-gateway-azure"
DEFAULT_REQUESTER = "LaetitiaMa1410"
RUNNER_CONTAINER = "runner"

REPO_RE = re.compile(r"^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$")
LOGIN_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
VERSION_RE = re.compile(r"^v?\d+(\.\d+){0,2}(-[0-9A-Za-z.]+)?$")
EXEC_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
MAX_TASK_CHARS = 20_000


class JobError(ValueError):
    """Invalid input or a failed call; the message is safe to show to the MCP client."""


# --------------------------------------------------------------------------- pure helpers
def normalize_version(version: str) -> str:
    """'1.1.0' / 'v1.1.0' / 'v1' / 'v1.1.0-rc.1' -> image tag with a leading v."""
    version = (version or "").strip()
    if not VERSION_RE.match(version):
        raise JobError(f"harness_version must look like v1.2.3, got {version!r}")
    return version if version.startswith("v") else "v" + version


@dataclass
class Settings:
    job_id: str
    runner_repo: str
    default_version: str = DEFAULT_VERSION
    allowed_repos: frozenset[str] = field(default_factory=lambda: frozenset({DEFAULT_ALLOWED.lower()}))
    requested_by: str = DEFAULT_REQUESTER

    @classmethod
    def from_env(cls, env=None) -> "Settings":
        env = os.environ if env is None else env
        missing = [k for k in ("AGENT_JOB_ID", "AGENT_RUNNER_REPO") if not env.get(k)]
        if missing:
            raise JobError(f"missing settings {missing} (terraform output mcp_settings, see mcp/README.md)")
        allowed = re.split(r"[\s,]+", env.get("AGENT_ALLOWED_REPOS") or DEFAULT_ALLOWED)
        return cls(job_id=env["AGENT_JOB_ID"].rstrip("/"), runner_repo=env["AGENT_RUNNER_REPO"],
                   default_version=normalize_version(env.get("AGENT_HARNESS_VERSION") or DEFAULT_VERSION),
                   allowed_repos=frozenset(r.lower() for r in allowed if r),
                   requested_by=env.get("AGENT_REQUESTED_BY") or DEFAULT_REQUESTER)


def check_repo(repo: str, allowed: frozenset[str]) -> str:
    repo = (repo or "").strip()
    if not REPO_RE.match(repo):
        raise JobError(f"repo must be owner/name, got {repo!r}")
    if repo.lower() not in allowed:
        raise JobError(f"repo {repo} is not in the allowlist ({', '.join(sorted(allowed))})")
    return repo


def check_login(login: str) -> str:
    if not LOGIN_RE.match(login or ""):
        raise JobError(f"invalid GitHub login {login!r}")
    return login


def check_task(task: str) -> str:
    task = (task or "").strip()
    if not task:
        raise JobError("task is empty")
    if len(task) > MAX_TASK_CHARS:
        raise JobError(f"task is longer than {MAX_TASK_CHARS} characters")
    return task


def check_job_id(job_id: str) -> str:
    if not EXEC_RE.match(job_id or ""):
        raise JobError(f"invalid job_id {job_id!r}")
    return job_id


def issue_for(task: str, requested_by: str, version: str, requested_via: str | None = None) -> dict:
    first = task.splitlines()[0].strip()
    title = first if len(first) <= 80 else first[:77].rstrip() + "..."
    via = f" (signed in as `{requested_via.replace('`', '')}`)" if requested_via else ""
    body = (f"{task}\n\n---\n_Requested by @{requested_by}{via} via the agent-harness job service "
            f"(harness {version}). The planner writes a spec, the dev agent opens one PR per task._")
    return {"title": title, "body": body}


def start_template(job_template: dict, image: str, env: dict[str, str]) -> dict:
    """Execution template = the job's template with a pinned image and extra env.

    An execution template replaces the containers, so command, resources and the secretRef env of the
    job are copied over rather than re-declared here.
    """
    containers = copy.deepcopy(job_template.get("containers") or [])
    runner = next((c for c in containers if c.get("name") == RUNNER_CONTAINER), None)
    if runner is None:
        raise JobError(f"job has no container named {RUNNER_CONTAINER!r}")
    runner["image"] = image
    kept = [e for e in runner.get("env") or [] if e.get("name") not in env]
    runner["env"] = kept + [{"name": k, "value": v} for k, v in env.items()]
    runner.pop("probes", None)
    return {"containers": containers}


def execution_env(execution: dict) -> dict[str, str]:
    containers = (execution.get("properties", {}).get("template") or {}).get("containers") or []
    runner = next((c for c in containers if c.get("name") == RUNNER_CONTAINER), {})
    return {e["name"]: e.get("value", "") for e in runner.get("env") or [] if "value" in e}


def agent_prs(pulls: list[dict], issue: int) -> list[dict]:
    prefix = f"agent/issue-{issue}-"
    return [{"number": p["number"], "url": p["html_url"], "title": p["title"], "state": p["state"],
             "merged": bool(p.get("merged_at")), "branch": p["head"]["ref"]}
            for p in pulls if p.get("head", {}).get("ref", "").startswith(prefix)]


def portal_url(resource_id: str) -> str:
    return f"https://portal.azure.com/#resource{resource_id}"


# --------------------------------------------------------------------------- side effects
class Arm:
    def __init__(self, credential=None):
        self._credential = credential

    def _token(self) -> str:
        if self._credential is None:
            from azure.identity import DefaultAzureCredential

            self._credential = DefaultAzureCredential(exclude_interactive_browser_credential=True)
        return self._credential.get_token(f"{ARM}/.default").token

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        sep = "&" if "?" in path else "?"
        req = urllib.request.Request(
            f"{ARM}{path}{sep}api-version={API_VERSION}", method=method,
            data=json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None),
            headers={"Authorization": f"Bearer {self._token()}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
        except urllib.error.HTTPError as e:
            action = "/".join(path.rstrip("/").split("/")[-2:])
            raise JobError(f"Azure {method} {action}: HTTP {e.code} {e.read()[:300].decode(errors='replace')}") from None
        return json.loads(data) if data else {}


class GitHub:
    """Calls as the GitHub App, with a fresh repo-scoped installation token per call."""

    def __init__(self, credentials, app=github_app):
        self._credentials, self._app = credentials, app

    def call(self, method: str, path: str, repo: str, body: dict | None = None):
        app_id, key = self._credentials()
        try:
            token = self._app.installation_token(app_id, key, repo)["token"]
            return self._app.api(method, path, token, body)
        except self._app.GitHubError as e:
            raise JobError(str(e)) from None


class AgentJobs:
    def __init__(self, settings: Settings, arm: Arm | None = None, github: GitHub | None = None):
        self.s = settings
        self.arm = arm or Arm()
        self.gh = github or GitHub(self.app_credentials)
        self._app_creds: tuple[str, str] | None = None

    def app_credentials(self) -> tuple[str, str]:
        if self._app_creds is None:
            secrets = {s["name"]: s.get("value", "")
                       for s in self.arm.call("POST", f"{self.s.job_id}/listSecrets").get("value", [])}
            app_id, key = secrets.get("github-app-id", ""), secrets.get("github-app-private-key", "")
            if app_id in ("", "unset") or key in ("", "unset"):
                raise JobError("GitHub App is not set up yet (python mcp/setup_secrets.py, see mcp/README.md)")
            self._app_creds = (app_id, key)
        return self._app_creds

    def start_job(self, repo: str, task: str, harness_version: str | None = None,
                  requested_by: str | None = None, requested_via: str | None = None) -> dict:
        repo = check_repo(repo, self.s.allowed_repos)
        task = check_task(task)
        version = normalize_version(harness_version) if harness_version else self.s.default_version
        actor = check_login(requested_by or self.s.requested_by)
        job = self.arm.call("GET", self.s.job_id)  # fail before the issue exists if Azure access is missing
        issue = self.gh.call("POST", f"/repos/{repo}/issues", repo, issue_for(task, actor, version, requested_via))
        template = start_template(job["properties"]["template"], f"{self.s.runner_repo}:{version}",
                                  {"JOB_REPO": repo, "JOB_ISSUE": str(issue["number"]), "JOB_REQUESTED_BY": actor,
                                   "HARNESS_VERSION": version})
        started = self.arm.call("POST", f"{self.s.job_id}/start", template)
        name = started.get("name") or started.get("id", "").rsplit("/", 1)[-1]
        return {"job_id": name, "repo": repo, "issue": issue["number"], "issue_url": issue["html_url"],
                "harness_version": version, "requested_by": actor, "status": "Running",
                "portal_url": portal_url(started.get("id") or f"{self.s.job_id}/executions/{name}")}

    def get_status(self, job_id: str) -> dict:
        name = check_job_id(job_id)
        ex = self.arm.call("GET", f"{self.s.job_id}/executions/{name}")
        props, env = ex.get("properties", {}), execution_env(ex)
        result = {"job_id": name, "status": props.get("status", "Unknown"), "started": props.get("startTime"),
                  "ended": props.get("endTime"), "repo": env.get("JOB_REPO"),
                  "harness_version": env.get("HARNESS_VERSION"),
                  "portal_url": portal_url(ex.get("id") or f"{self.s.job_id}/executions/{name}"),
                  "pull_requests": []}
        repo, issue = env.get("JOB_REPO"), env.get("JOB_ISSUE", "")
        if repo and issue.isdigit():
            check_repo(repo, self.s.allowed_repos)
            result.update(issue=int(issue), issue_url=f"https://github.com/{repo}/issues/{issue}")
            pulls = self.gh.call("GET", f"/repos/{repo}/pulls?state=all&per_page=100&sort=created&direction=desc", repo)
            result["pull_requests"] = agent_prs(pulls, int(issue))
        return result

    def cancel(self, job_id: str) -> dict:
        name = check_job_id(job_id)
        self.arm.call("POST", f"{self.s.job_id}/executions/{name}/stop")
        return {"job_id": name, "status": "Stopping"}


# --------------------------------------------------------------------------- CLI
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="agent-harness job service (same logic as the MCP tools)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start")
    s.add_argument("--repo", required=True)
    s.add_argument("--task", required=True, help="task text, or @file to read it from a file")
    s.add_argument("--harness-version")
    s.add_argument("--requested-by")
    for cmd in ("status", "cancel"):
        sub.add_parser(cmd).add_argument("job_id")
    a = ap.parse_args(argv)
    try:
        jobs = AgentJobs(Settings.from_env())
        if a.cmd == "start":
            task = Path(a.task[1:]).read_text() if a.task.startswith("@") else a.task
            out = jobs.start_job(a.repo, task, a.harness_version, a.requested_by)
        elif a.cmd == "status":
            out = jobs.get_status(a.job_id)
        else:
            out = jobs.cancel(a.job_id)
    except JobError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
