"""GitHub App credentials -> short-lived installation tokens (job runner and MCP server).

The App (agent-harness-bot) is installed only on the allowed repos. A token is scoped to one repo and
expires after one hour, so callers fetch a fresh one per step instead of caching it.
Needs PyJWT + cryptography (runner/requirements-job.txt); HTTP is stdlib.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

API = "https://api.github.com"


class GitHubError(RuntimeError):
    pass


def normalize_key(pem: str) -> str:
    """Accepts the PEM with real newlines or with literal '\\n' (as pasted into env/secret stores)."""
    return pem.replace("\\n", "\n").strip() + "\n"


def app_jwt(app_id: str, private_key: str, now: int | None = None) -> str:
    import jwt  # PyJWT

    now = int(time.time()) if now is None else now
    # iat 60 s in the past against clock skew; GitHub allows at most 10 min lifetime.
    claims = {"iat": now - 60, "exp": now + 540, "iss": str(app_id)}
    return jwt.encode(claims, normalize_key(private_key), algorithm="RS256")


def api(method: str, path: str, token: str | None, body: dict | None = None) -> dict | list:
    req = urllib.request.Request(
        API + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
                 "User-Agent": "agent-harness", **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = r.read()
    except urllib.error.HTTPError as e:
        raise GitHubError(f"{method} {path}: HTTP {e.code} {e.read()[:300].decode(errors='replace')}") from None
    return json.loads(data) if data else {}


def installation_token(app_id: str, private_key: str, repo: str) -> dict:
    """{'token', 'expires_at', ...} for `owner/name`, limited to that one repository."""
    owner_jwt = app_jwt(app_id, private_key)
    inst = api("GET", f"/repos/{repo}/installation", owner_jwt)
    return api("POST", f"/app/installations/{inst['id']}/access_tokens", owner_jwt,
               {"repositories": [repo.split("/", 1)[1]]})


def bot_identity(app_id: str, private_key: str) -> tuple[str, str]:
    """git author for commits made as the App: ('<slug>[bot]', '<user id>+<slug>[bot]@users.noreply...')."""
    slug = api("GET", "/app", app_jwt(app_id, private_key))["slug"]
    login = f"{slug}[bot]"
    user = api("GET", f"/users/{login}", None)  # public; an App JWT may only call /app endpoints
    return login, f"{user['id']}+{login}@users.noreply.github.com"
