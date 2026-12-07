"""MCP server of the agent-harness job service (tools start_job, get_status, cancel).

Local (stdio):   python mcp/server.py
HTTP (later on ACA behind Entra auth):  python mcp/server.py --http --port 8000
Settings and setup: mcp/README.md. The tools are thin wrappers around mcp/agent_jobs.py.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent_jobs import AgentJobs, JobError, Settings  # noqa: E402

from mcp.server.mcpserver import MCPServer  # noqa: E402
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402

server = MCPServer(
    "agent-harness-jobs",
    instructions=(
        "Starts agent-harness runs on allowlisted GitHub repos. start_job turns a task into a GitHub issue, "
        "then the planner writes a spec and the dev agent opens one PR per task; a human reviews and merges. "
        "Poll get_status with the returned job_id (runs take minutes to an hour)."),
)
_jobs: AgentJobs | None = None


def call(method: str, *args):
    """Runs an AgentJobs method; JobError messages reach the client (other errors stay generic)."""
    global _jobs
    try:
        if _jobs is None:
            _jobs = AgentJobs(Settings.from_env())
        return getattr(_jobs, method)(*args)
    except JobError as e:
        raise ToolError(str(e)) from None


@server.tool()
def start_job(repo: str, task: str, harness_version: str | None = None) -> dict:
    """Start an agent run: task -> issue -> spec -> PRs in `repo`.

    Args:
        repo: owner/name, must be on the server's allowlist.
        task: what to change, in plain language (becomes the issue body).
        harness_version: runner image tag such as v1.1.0; default is the server's pinned version.
    """
    return call("start_job", repo, task, harness_version)


@server.tool()
def get_status(job_id: str) -> dict:
    """Status of a run (Running, Succeeded, Failed, Stopped), its issue and the PRs it opened."""
    return call("get_status", job_id)


@server.tool()
def cancel(job_id: str) -> dict:
    """Stop a running job. Branches and PRs it already pushed stay."""
    return call("cancel", job_id)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--http", action="store_true", help="streamable HTTP instead of stdio")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    if a.http:
        server.run("streamable-http", host=a.host, port=a.port)
    else:
        server.run()


if __name__ == "__main__":
    main()
