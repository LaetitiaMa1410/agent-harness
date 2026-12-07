"""One-time setup of the job's GitHub credentials, run locally by an admin (needs `az login`).

  python mcp/setup_secrets.py            # then open http://localhost:8765

1. "Create GitHub App" posts an App manifest to GitHub (permissions: contents, issues, pull requests
   read/write, metadata read; no webhook). GitHub redirects back here with a one-time code, which is
   exchanged for the App id and private key (POST /app-manifests/{code}/conversions).
2. Install the App on the allowed repos only (link shown after step 1).
3. Paste a fine-grained PAT with only the "Copilot Requests" account permission (the Copilot CLI cannot
   use App tokens).

The values go straight into the ACA job's secrets via ARM (github-app-id, github-app-private-key,
copilot-github-token). Nothing is written to disk or logged. The page listens on 127.0.0.1 only and
every form carries a per-process nonce.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import secrets
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent_jobs import Arm, JobError  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "runner"))
import github_app  # noqa: E402

SECRET_NAMES = ("github-app-id", "github-app-private-key", "copilot-github-token")
PERMISSIONS = {"contents": "write", "issues": "write", "pull_requests": "write", "metadata": "read"}


def manifest(name: str, redirect_url: str, homepage: str) -> dict:
    return {"name": name, "url": homepage, "redirect_url": redirect_url, "public": False,
            "hook_attributes": {"url": homepage, "active": False}, "default_permissions": PERMISSIONS,
            "default_events": []}


def merged_secrets(current: list[dict], updates: dict[str, str]) -> list[dict]:
    """PATCH replaces the whole secrets list, so unchanged values are sent back as they are."""
    values = {s["name"]: s.get("value", "") for s in current}
    unknown = set(updates) - set(SECRET_NAMES)
    if unknown:
        raise JobError(f"unknown secrets {sorted(unknown)}")
    values.update(updates)
    return [{"name": k, "value": v} for k, v in sorted(values.items())]


def check_pat(token: str) -> str:
    token = token.strip()
    if not token.startswith("github_pat_"):
        raise JobError("expected a fine-grained PAT (github_pat_...)")
    return token


class JobSecrets:
    def __init__(self, job_id: str, arm: Arm | None = None):
        self.job_id, self.arm = job_id, arm or Arm()

    def current(self) -> list[dict]:
        return self.arm.call("POST", f"{self.job_id}/listSecrets").get("value", [])

    def status(self) -> dict[str, bool]:
        values = {s["name"]: s.get("value", "") for s in self.current()}
        return {n: values.get(n, "unset") not in ("", "unset") for n in SECRET_NAMES}

    def set(self, **updates: str) -> None:
        body = {"properties": {"configuration": {"secrets": merged_secrets(self.current(), updates)}}}
        self.arm.call("PATCH", self.job_id, body)


PAGE = """<!doctype html><meta charset="utf-8"><title>agent-harness setup</title>
<style>body{{font:15px system-ui;max-width:46rem;margin:2rem auto;padding:0 1rem}}
.ok{{color:#1a7f37}}.no{{color:#cf222e}}button{{font-size:15px;padding:.4rem .9rem}}input{{width:100%;font:14px monospace}}</style>
<h1>agent-harness job service: setup</h1>
<p>Job: <code>{job}</code></p>{flash}
<h2>1. GitHub App <span class="{c1}">{s1}</span></h2>
<form action="https://github.com/settings/apps/new?state={nonce}" method="post">
<input type="hidden" name="manifest" value="{manifest}">
<p>Name: <b>{name}</b> · permissions: contents, issues, pull requests (read/write), metadata (read) · no webhook</p>
<button>Create GitHub App on GitHub</button></form>
<h2>2. Install the App</h2><p>{install}</p>
<h2>3. Copilot token <span class="{c3}">{s3}</span></h2>
<p><a href="https://github.com/settings/personal-access-tokens/new" target="_blank">Create a fine-grained PAT</a>:
repository access "Public repositories" (no repo permissions) and under <i>Account permissions</i> only
<b>Copilot Requests: Read-only</b>. Paste it here:</p>
<form action="/pat" method="post"><input type="hidden" name="nonce" value="{nonce}">
<input name="token" type="password" autocomplete="off" placeholder="github_pat_..."><p><button>Save to job secret</button></p></form>
"""


def make_handler(store: JobSecrets, name: str, port: int, homepage: str):
    nonce = secrets.token_urlsafe(24)
    state = {"install": ""}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # never log query strings (they carry the one-time code)
            sys.stderr.write(f"setup: {self.command} {urllib.parse.urlsplit(self.path).path}\n")

        def page(self, flash: str = "", code: int = 200) -> None:
            st = store.status()
            app_ok, pat_ok = st["github-app-id"] and st["github-app-private-key"], st["copilot-github-token"]
            install = state["install"] or ("Use <i>Install App</i> on the App's settings page and select only "
                                            "the allowed repositories." if app_ok else "after step 1")
            body = PAGE.format(
                job=html.escape(store.job_id.rsplit("/", 1)[-1]), flash=flash, nonce=nonce, name=html.escape(name),
                manifest=html.escape(json.dumps(manifest(name, f"http://localhost:{port}/callback", homepage))),
                c1="ok" if app_ok else "no", s1="✓ set" if app_ok else "not set", install=install,
                c3="ok" if pat_ok else "no", s3="✓ set" if pat_ok else "not set").encode()
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            url = urllib.parse.urlsplit(self.path)
            q = dict(urllib.parse.parse_qsl(url.query))
            try:
                if url.path == "/":
                    return self.page()
                if url.path == "/callback":
                    if not secrets.compare_digest(q.get("state", ""), nonce) or not q.get("code"):
                        return self.page('<p class="no">Invalid callback (state mismatch).</p>', 400)
                    app = github_app.api("POST", f"/app-manifests/{urllib.parse.quote(q['code'])}/conversions", None)
                    store.set(**{"github-app-id": str(app["id"]), "github-app-private-key": app["pem"]})
                    link = f"https://github.com/apps/{app['slug']}/installations/new"
                    state["install"] = (f'<a href="{html.escape(link)}" target="_blank">Install {html.escape(app["slug"])}'
                                        "</a> and choose <i>Only select repositories</i> → the allowed repos.")
                    return self.page(f'<p class="ok">App {html.escape(app["slug"])} (id {app["id"]}) created; '
                                     "id and key stored in the job secrets.</p>")
                self.send_error(404)
            except (JobError, github_app.GitHubError) as e:
                self.page(f'<p class="no">{html.escape(str(e))}</p>', 502)

        def do_POST(self):
            if self.path != "/pat":
                return self.send_error(404)
            length = min(int(self.headers.get("Content-Length") or 0), 10_000)
            form = dict(urllib.parse.parse_qsl(self.rfile.read(length).decode()))
            if not secrets.compare_digest(form.get("nonce", ""), nonce):
                return self.page('<p class="no">Invalid form (nonce).</p>', 400)
            try:
                store.set(**{"copilot-github-token": check_pat(form.get("token", ""))})
                self.page('<p class="ok">Copilot token stored in the job secret.</p>')
            except JobError as e:
                self.page(f'<p class="no">{html.escape(str(e))}</p>', 400)

    return Handler


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--name", default="agent-harness-bot", help="GitHub App name (globally unique)")
    ap.add_argument("--homepage", default="https://github.com/LaetitiaMa1410/agent-harness")
    a = ap.parse_args()
    if not (job_id := os.environ.get("AGENT_JOB_ID")):
        raise SystemExit("set AGENT_JOB_ID (terraform output mcp_settings)")
    store = JobSecrets(job_id.rstrip("/"))
    store.status()  # fail fast without Azure access
    httpd = HTTPServer(("127.0.0.1", a.port), make_handler(store, a.name, a.port, a.homepage))
    print(f"setup: open http://localhost:{a.port}  (Ctrl+C to stop)")
    httpd.serve_forever()


if __name__ == "__main__":
    main()
