"""MCP server of the agent-harness job service (tools start_job, get_status, cancel).

Local (stdio):  python mcp/server.py
Hosted (ACA):   python mcp/server.py --http --host 0.0.0.0 --port 8000   (streamable HTTP on /mcp)

With ENTRA_TENANT_ID + ENTRA_CLIENT_ID set, --http requires an Entra bearer token (mcp/entra_auth.py) and
serves the OAuth protected-resource metadata for MCP_PUBLIC_URL. --http without them only binds to
localhost. Settings and setup: mcp/README.md. The tools are thin wrappers around mcp/agent_jobs.py.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent_jobs import AgentJobs, JobError, Settings  # noqa: E402
from entra_auth import EntraConfig, EntraTokenVerifier, extra_apps  # noqa: E402

from mcp.server.auth.middleware.auth_context import get_access_token  # noqa: E402
from mcp.server.auth.settings import AuthSettings  # noqa: E402
from mcp.server.mcpserver import MCPServer  # noqa: E402
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402
from mcp.server.transport_security import TransportSecuritySettings  # noqa: E402
from mcp.types import ToolAnnotations  # noqa: E402

log = logging.getLogger("agent-harness-jobs")
INSTRUCTIONS = (
    "Starts agent-harness runs on allowlisted GitHub repos. start_job turns a task into a GitHub issue, "
    "then the planner writes a spec and the dev agent opens one PR per task; a human reviews and merges. "
    "Poll get_status with the returned job_id (runs take minutes to an hour).")
_jobs: AgentJobs | None = None


def call(method: str, *args, **kwargs):
    """Runs an AgentJobs method; JobError messages reach the client (other errors stay generic)."""
    global _jobs
    try:
        if _jobs is None:
            _jobs = AgentJobs(Settings.from_env())
        return getattr(_jobs, method)(*args, **kwargs)
    except JobError as e:
        raise ToolError(str(e)) from None


def caller() -> str | None:
    """Signed-in Entra user of the current request (hosted mode), for the issue text and the audit log."""
    token = get_access_token()
    return (token.claims or {}).get("caller") if token else None


def register_tools(server: MCPServer) -> None:
    # Annotations: clients such as M365 Copilot Cowork ask the user to confirm tools that aren't read-only.
    @server.tool(annotations=ToolAnnotations(title="Start agent job", read_only_hint=False, destructive_hint=False,
                                             idempotent_hint=False, open_world_hint=True))
    def start_job(repo: str, task: str, harness_version: str | None = None) -> dict:
        """Start an agent run: task -> issue -> spec -> PRs in `repo`.

        Args:
            repo: owner/name, must be on the server's allowlist.
            task: what to change, in plain language (becomes the issue body).
            harness_version: runner image tag such as v1.1.0; default is the server's pinned version.
        """
        who = caller()
        result = call("start_job", repo, task, harness_version, requested_via=who)
        log.info("AUDIT caller=%s action=job.start repo=%s job=%s issue=%s", who, repo, result["job_id"],
                 result["issue"])
        return result

    @server.tool(annotations=ToolAnnotations(title="Agent job status", read_only_hint=True, open_world_hint=True))
    def get_status(job_id: str) -> dict:
        """Status of a run (Running, Succeeded, Failed, Stopped), its issue and the PRs it opened."""
        return call("get_status", job_id)

    @server.tool(annotations=ToolAnnotations(title="Cancel agent job", read_only_hint=False, destructive_hint=True,
                                             idempotent_hint=True, open_world_hint=True))
    def cancel(job_id: str) -> dict:
        """Stop a running job. Branches and PRs it already pushed stay."""
        log.info("AUDIT caller=%s action=job.cancel job=%s", caller(), job_id)
        return call("cancel", job_id)


def build(entra: EntraConfig | None = None, public_url: str | None = None) -> MCPServer:
    if entra is None:
        server = MCPServer("agent-harness-jobs", instructions=INSTRUCTIONS)
    else:
        if not public_url:
            raise SystemExit("MCP_PUBLIC_URL is required with Entra auth (resource URL, e.g. https://<fqdn>/mcp)")
        auth = AuthSettings(issuer_url=entra.issuer, resource_server_url=public_url,
                            required_scopes=[entra.full_scope], validate_token_resource=False)
        server = MCPServer("agent-harness-jobs", instructions=INSTRUCTIONS, auth=auth,
                           token_verifier=EntraTokenVerifier(entra, extra_apps(os.environ.get("ENTRA_EXTRA_APPS"))))
    register_tools(server)
    return server


server = build()  # stdio / local default; main() rebuilds for hosted mode


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--http", action="store_true", help="streamable HTTP instead of stdio")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    if not a.http:
        server.run()
        return
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    entra = EntraConfig.from_env()
    public_url = os.environ.get("MCP_PUBLIC_URL")
    if entra is None and a.host not in ("127.0.0.1", "localhost"):
        raise SystemExit("refusing to serve without Entra auth on a non-local address (set ENTRA_TENANT_ID/ENTRA_CLIENT_ID)")
    hosted = build(entra, public_url)

    @hosted.custom_route("/healthz", methods=["GET"], include_in_schema=False)
    async def healthz(_request):
        from starlette.responses import PlainTextResponse
        return PlainTextResponse("ok")

    security = None
    if public_url:
        host = urlsplit(public_url).netloc
        security = TransportSecuritySettings(enable_dns_rebinding_protection=True,
                                             allowed_hosts=[host, f"{a.host}:{a.port}", f"localhost:{a.port}"],
                                             allowed_origins=[f"https://{host}"])
    hosted.run("streamable-http", host=a.host, port=a.port, stateless_http=True, transport_security=security)


if __name__ == "__main__":
    main()
