"""ACA Job entrypoint (agent-jobs-runner): one GitHub issue -> spec -> one stacked PR per task.

Started by the MCP server (mcp/agent_jobs.py start_job), which creates the issue and passes:
  JOB_REPO          owner/name (must be in the server's allowlist and have the App installed)
  JOB_ISSUE         issue number with the task
  JOB_REQUESTED_BY  GitHub login that asked for the run (needs write access, checked by run_agent.py)
  JOB_RUN_URL       optional link to this execution (shown in issue comments)
Secrets (job secrets -> env): GITHUB_APP_ID, GITHUB_APP_PRIVATE_KEY, COPILOT_GITHUB_TOKEN.

Every GitHub write (clone, push, issue comments, PRs) uses a fresh, repo-scoped App installation token,
so PRs are authored by agent-harness-bot[bot] and trigger the consumer's pull_request workflows.
The App key never reaches run_agent.py or the agents; the Copilot CLI only sees COPILOT_GITHUB_TOKEN.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import github_app  # noqa: E402

APP_VARS = ("GITHUB_APP_ID", "GITHUB_APP_PRIVATE_KEY")


def required(env: dict[str, str], name: str) -> str:
    if not (value := env.get(name, "").strip()) or value == "unset":
        raise SystemExit(f"job: {name} is not set (see mcp/README.md, setup)")
    return value


def parse_outputs(text: str) -> dict[str, str]:
    """GITHUB_OUTPUT format as written by run_agent.set_output (key=value per line)."""
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)


def step_env(base: dict[str, str], repo: str, token: str, actor: str, workdir: Path, output: str) -> dict[str, str]:
    env = {k: v for k, v in base.items() if k not in APP_VARS}
    env.update({"GITHUB_TOKEN": token, "AGENT_PR_TOKEN": token, "GITHUB_REPOSITORY": repo, "GITHUB_ACTOR": actor,
                "GITHUB_OUTPUT": output, "AGENT_REPO_ROOT": str(workdir)})
    if url := base.get("JOB_RUN_URL"):
        env["AGENT_RUN_URL"] = url
    return env


class Job:
    def __init__(self, env: dict[str, str], workdir: Path, run=subprocess.run, app=github_app):
        self.env, self.workdir, self.run, self.app = env, workdir, run, app
        self.repo = required(env, "JOB_REPO")
        self.issue = int(required(env, "JOB_ISSUE"))
        self.actor = env.get("JOB_REQUESTED_BY") or ""
        self.app_id, self.key = required(env, "GITHUB_APP_ID"), required(env, "GITHUB_APP_PRIVATE_KEY")
        required(env, "COPILOT_GITHUB_TOKEN")

    def token(self) -> str:
        return self.app.installation_token(self.app_id, self.key, self.repo)["token"]

    def git(self, *args: str, cwd: Path | None = None) -> None:
        self.run(["git", *args], cwd=cwd, check=True)

    def clone(self) -> None:
        url = f"https://x-access-token:{self.token()}@github.com/{self.repo}.git"
        self.git("clone", "--quiet", url, str(self.workdir))
        # No credentials stay in the checkout; run_agent.py pushes/fetches with explicit token URLs.
        self.git("remote", "set-url", "origin", f"https://github.com/{self.repo}.git", cwd=self.workdir)
        name, email = self.app.bot_identity(self.app_id, self.key)
        self.git("config", "user.name", name, cwd=self.workdir)
        self.git("config", "user.email", email, cwd=self.workdir)

    def step(self, *args: str) -> dict[str, str]:
        with tempfile.NamedTemporaryFile("r", suffix=".out") as out:
            env = step_env(self.env, self.repo, self.token(), self.actor, self.workdir, out.name)
            p = self.run([sys.executable, str(HERE / "run_agent.py"), *args], cwd=self.workdir, env=env)
            if p.returncode:
                raise SystemExit(f"job: run_agent.py {args[0]} failed (exit {p.returncode})")
            return parse_outputs(Path(out.name).read_text())

    def main(self) -> int:
        self.clone()
        out = self.step("plan", "--issue", str(self.issue), "--actor", self.actor)
        tasks = json.loads(out.get("tasks") or "[]")
        print(f"job: {self.repo}#{self.issue}: {len(tasks)} task(s) {tasks}")
        for task in tasks:  # stacked: Tk builds on T(k-1), so strictly sequential
            self.step("dev", "--issue", str(self.issue), "--task", task)
        return 0


if __name__ == "__main__":
    sys.exit(Job(dict(os.environ), Path(os.environ.get("JOB_WORKDIR", "/work/repo"))).main())
