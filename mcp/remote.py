"""Call the hosted job service (streamable HTTP + Entra token) from a shell.

    python3 mcp/remote.py --url https://<host>/mcp --scope api://<client>/Jobs.Run tools
    python3 mcp/remote.py ... start --repo owner/name --task "..." [--harness-version v1.1.0]
    python3 mcp/remote.py ... status <job_id> | cancel <job_id>

The token comes from `az account get-access-token --scope <scope>` unless MCP_TOKEN is set.
--url and --scope default to MCP_URL and MCP_SCOPE.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import subprocess
import sys

import httpx2
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client


def token(scope: str) -> str:
    if os.environ.get("MCP_TOKEN"):
        return os.environ["MCP_TOKEN"]
    if not scope:
        sys.exit("set --scope/MCP_SCOPE or MCP_TOKEN")
    return subprocess.run(["az", "account", "get-access-token", "--scope", scope, "--query", "accessToken", "-o", "tsv"],
                          check=True, capture_output=True, text=True).stdout.strip()


async def call(url: str, bearer: str, tool: str | None, args: dict) -> int:
    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {bearer}"}, timeout=120) as http:
        async with streamable_http_client(url, http_client=http) as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await session.initialize()
                if tool is None:
                    for t in (await session.list_tools()).tools:
                        print(f"{t.name}: {(t.description or '').splitlines()[0]}")
                    return 0
                result = await session.call_tool(tool, args)
                for c in result.content:
                    print(getattr(c, "text", c))
                return 1 if result.is_error else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", default=os.environ.get("MCP_URL"))
    ap.add_argument("--scope", default=os.environ.get("MCP_SCOPE"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("tools")
    s = sub.add_parser("start")
    s.add_argument("--repo", required=True)
    s.add_argument("--task", required=True)
    s.add_argument("--harness-version")
    for name in ("status", "cancel"):
        sub.add_parser(name).add_argument("job_id")
    a = ap.parse_args(argv)
    if not a.url:
        ap.error("--url or MCP_URL is required")
    if a.cmd == "tools":
        tool, args = None, {}
    elif a.cmd == "start":
        tool, args = "start_job", {"repo": a.repo, "task": a.task}
        if a.harness_version:
            args["harness_version"] = a.harness_version
    else:
        tool, args = {"status": "get_status", "cancel": "cancel"}[a.cmd], {"job_id": a.job_id}
    return asyncio.run(call(a.url, token(a.scope), tool, args))


if __name__ == "__main__":
    sys.exit(main())
