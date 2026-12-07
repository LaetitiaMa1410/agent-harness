#!/usr/bin/env python3
"""ACA Sandbox execution backend (Phase 2, see HARNESS.md "Agent run").

One sandbox per agent call: the runner ships the checkout in as a git bundle, runs the same
Copilot CLI command inside, and gets back (a) new commits as a bundle and (b) uncommitted changes
as a binary patch. Applied locally, the checkout looks exactly as if the agent had run here, so
all guards in run_agent.py stay unchanged. The sandbox is deleted afterwards.

Network: egress is default-deny. Only the GitHub/Copilot API hosts are reachable, and the egress
proxy sets their Authorization header from a sandbox-group secret, so the token is never inside
the sandbox (the CLI only sees a placeholder).

Config (env): AZURE_SUBSCRIPTION_ID, SANDBOX_RG, SANDBOX_GROUP, SANDBOX_REGION, SANDBOX_IMAGE
(<acr>/agent:<tag>), SANDBOX_UAMI_CLIENT_ID, optional SANDBOX_TOKEN_IN_ENV=1 (fallback: pass the
token as env var instead of proxy injection).

`python runner/aca_sandbox.py probe` creates one sandbox and checks Copilot auth + egress deny.
Requires `pip install azure-containerapps-sandbox azure-identity` (imported lazily).
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import shlex
import subprocess
import sys
import tarfile
import time
import uuid
from dataclasses import dataclass, replace
from pathlib import Path

WORK = "/work"
REPO = f"{WORK}/repo"
OUTD = f"{WORK}/out"
SECRET_KEY = "token"
PLACEHOLDER_TOKEN = "github_pat_injected_by_egress_proxy"
# Hosts the Copilot CLI talks to. The proxy injects the token on all of them.
INJECT_HOSTS = [
    "api.github.com",
    "api.githubcopilot.com",
    "api.individual.githubcopilot.com",
    "api.business.githubcopilot.com",
    "api.enterprise.githubcopilot.com",
]
# Reachable without credentials (telemetry etc.); everything else is denied.
ALLOW_HOSTS = ["*.githubcopilot.com"]
LABEL_IMAGE = "image-ref"


@dataclass
class Config:
    subscription: str
    resource_group: str
    group: str
    region: str
    image: str
    uami_client_id: str
    token_in_env: bool = False
    cpu: str = "2000m"
    memory: str = "4096Mi"

    @classmethod
    def from_env(cls) -> "Config":
        need = ["AZURE_SUBSCRIPTION_ID", "SANDBOX_RG", "SANDBOX_GROUP", "SANDBOX_REGION", "SANDBOX_IMAGE",
                "SANDBOX_UAMI_CLIENT_ID"]
        if missing := [k for k in need if not os.environ.get(k)]:
            raise RuntimeError(f"aca-sandbox backend needs env {', '.join(missing)}")
        e = os.environ
        return cls(e["AZURE_SUBSCRIPTION_ID"], e["SANDBOX_RG"], e["SANDBOX_GROUP"], e["SANDBOX_REGION"],
                   e["SANDBOX_IMAGE"], e["SANDBOX_UAMI_CLIENT_ID"], e.get("SANDBOX_TOKEN_IN_ENV") == "1")


# --------------------------------------------------------------------------- pure helpers
def egress_policy_dict(secret_id: str | None) -> dict:
    """Default deny; Copilot/GitHub API hosts get the token injected from the group secret."""
    rules = []
    if secret_id:
        rules = [{
            "name": f"inject-{h.replace('.', '-')}",
            "match": {"host": h},
            "action": {"type": "Transform", "headers": [{
                "operation": "Set", "name": "Authorization",
                "valueRef": {"secretRef": {"secretId": secret_id, "secretKey": SECRET_KEY,
                                           "format": "Bearer {value}"}},
            }]},
        } for h in INJECT_HOSTS]
    host_rules = [{"pattern": h, "action": "Allow"} for h in [*INJECT_HOSTS, *ALLOW_HOSTS]]
    return {"defaultAction": "Deny", "trafficInspection": "Full", "hostRules": host_rules, "rules": rules}


def run_script(cmd: list[str]) -> str:
    """Shell script executed (detached) in the sandbox: clone, run agent, export results."""
    return f"""#!/bin/bash
set -u
mkdir -p {OUTD}
cd {WORK}
git clone -q {WORK}/in.bundle {REPO} && cd {REPO} && git checkout -q -B "$(cat {WORK}/branch)" HEAD
[ -f {WORK}/extra.tar ] && tar -xf {WORK}/extra.tar -C {REPO}
start=$(git rev-parse HEAD)
set -a; . {WORK}/env; set +a
{shlex.join(cmd)} >{OUTD}/stdout 2>{OUTD}/stderr
code=$?
git bundle create {OUTD}/out.bundle "$start..HEAD" >/dev/null 2>&1 || true
git add -A && git diff --cached --binary HEAD >{OUTD}/changes.patch && git reset -q
echo $code >{OUTD}/exit_code
"""


def pack(paths: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, data in paths.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def image_label(image: str) -> str:
    return hashlib.sha256(image.encode()).hexdigest()[:16]


# --------------------------------------------------------------------------- Azure side
class Sandboxes:
    def __init__(self, cfg: Config):
        from azure.containerapps.sandbox import SandboxGroupClient, endpoint_for_region
        from azure.identity import AzureCliCredential, DefaultAzureCredential

        self.cfg = cfg
        cred = AzureCliCredential() if os.environ.get("SANDBOX_AUTH", "cli") == "cli" else DefaultAzureCredential()
        self.group = SandboxGroupClient(endpoint_for_region(cfg.region), cred, subscription_id=cfg.subscription,
                                        resource_group=cfg.resource_group, sandbox_group=cfg.group)

    def disk_image(self) -> str:
        """Ready disk image for SANDBOX_IMAGE (built once per image tag, then reused)."""
        label = image_label(self.cfg.image)
        for img in self.group.list_disk_images():
            if (img.labels or {}).get(LABEL_IMAGE) == label:
                state = getattr(img.status, "state", None)
                if state == "Ready":
                    return img.id
                if state != "Failed":
                    return self._wait_image(img.id)
        body = {"labels": {LABEL_IMAGE: label, "app": "agent-harness"},
                "source": {"kind": "registry", "imageUrl": self.cfg.image,
                           "managedIdentityClientId": self.cfg.uami_client_id}}
        # Public create_disk_image() uses the legacy endpoint without managed-identity pulls.
        raw = self.group._dp_put(f"{self.group._group_path}/diskimages/v2", body)
        print(f"building disk image from {self.cfg.image} …")
        return self._wait_image(raw["id"])

    def _wait_image(self, image_id: str) -> str:
        for _ in range(300):
            img = self.group.get_disk_image(image_id)
            state = getattr(img.status, "state", None)
            if state == "Ready":
                return image_id
            if state == "Failed":
                raise RuntimeError(f"disk image build failed: {getattr(img.status, 'message', '')}")
            time.sleep(3)
        raise RuntimeError("disk image build timed out")

    def put_token(self, token: str) -> str:
        secret_id = "copilot-token"
        self.group.upsert_secret(secret_id, {SECRET_KEY: token})
        return secret_id

    def create(self, labels: dict[str, str], secret_id: str | None):
        from azure.containerapps.sandbox import EgressPolicy

        policy = EgressPolicy._from_dict(egress_policy_dict(secret_id))
        return self.group.begin_create_sandbox(
            disk=None, disk_id=self.disk_image(), cpu=self.cfg.cpu, memory=self.cfg.memory,
            labels=labels, egress_policy=policy, auto_suspend_seconds=3600,
        ).result()

    def delete_labeled(self, labels: dict[str, str]) -> int:
        n = 0
        for s in self.group.list_sandboxes(labels=labels):
            self.group.get_sandbox_client(s.id).delete()
            n += 1
        return n


def decisions_summary(sbx) -> dict:
    try:
        d = sbx.get_egress_decisions()
    except Exception as e:  # preview API; evidence only
        return {"error": str(e)}
    raw = getattr(d, "_raw", None) or getattr(d, "__dict__", {})
    return json.loads(json.dumps(raw, default=lambda o: getattr(o, "__dict__", str(o))))


# --------------------------------------------------------------------------- backend
class AcaSandboxBackend:
    """Runs one agent request in a fresh ACA Sandbox (same interface as LocalBackend)."""

    def __init__(self, *, copilot_cmd, result, guard_error, cfg: Config | None = None):
        self.copilot_cmd, self.result, self.guard_error = copilot_cmd, result, guard_error
        self.cfg = cfg or Config.from_env()
        self.sbx = Sandboxes(self.cfg)
        self.secret_id: str | None = None

    def run(self, req):
        root = Path(req.workdir)
        token = os.environ.get("COPILOT_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN", "")
        if not token:
            raise self.guard_error("aca-sandbox: COPILOT_GITHUB_TOKEN missing")
        if not self.cfg.token_in_env and not self.secret_id:
            self.secret_id = self.sbx.put_token(token)
        env_token = token if self.cfg.token_in_env else PLACEHOLDER_TOKEN

        cmd = self.copilot_cmd(replace(req, workdir=Path(REPO), transcript=Path(f"{OUTD}/transcript.md")))
        branch = git(root, "rev-parse", "--abbrev-ref", "HEAD").strip()
        bundle = subprocess.run(["git", "bundle", "create", "-", "HEAD"], cwd=root, capture_output=True,
                                check=True).stdout
        out_dir = root / ".agent-run"
        extra = {f".agent-run/{p.name}": p.read_bytes() for p in out_dir.glob("*") if p.is_file()} \
            if out_dir.is_dir() else {}

        run_id = os.environ.get("GITHUB_RUN_ID", "local")
        labels = {"app": "agent-harness", "run": run_id, "agent": req.agent, "id": uuid.uuid4().hex[:8]}
        t0 = time.time()
        sbx = self.sbx.create(labels, None if self.cfg.token_in_env else self.secret_id)
        print(f"[aca] sandbox {labels['id']} for {req.agent} ready in {time.time() - t0:.0f}s")
        try:
            sbx.write_file(f"{WORK}/in.bundle", bundle)
            sbx.write_file(f"{WORK}/branch", branch or "agent")
            sbx.write_file(f"{WORK}/env", env_file(root, env_token, otel=bool(getattr(req, "otel", None))), mode="600")
            if extra:
                sbx.write_file(f"{WORK}/extra.tar", pack(extra))
            sbx.write_file(f"{WORK}/run.sh", run_script(cmd), mode="755")
            sbx.exec(f"setsid nohup {WORK}/run.sh >{WORK}/run.log 2>&1 </dev/null &")
            code = self._wait(sbx, req.timeout_s)
            stdout = self._read(sbx, f"{OUTD}/stdout").decode(errors="replace")
            stderr = self._read(sbx, f"{OUTD}/stderr").decode(errors="replace")
            print(f"--- {req.agent} output (tail) ---\n{stdout[-3000:]}\n--- stderr (tail) ---\n{stderr[-3000:]}")
            self._apply(sbx, root)
            if req.transcript:
                Path(req.transcript).write_bytes(self._read(sbx, f"{OUTD}/transcript.md"))
            if getattr(req, "otel", None):
                Path(req.otel).write_bytes(self._read(sbx, f"{OUTD}/otel.jsonl"))
            (out_dir / f"{req.agent}-egress.json").write_text(json.dumps(decisions_summary(sbx), indent=2))
            return self.result(code == 0, stdout, code)
        finally:
            try:
                sbx.delete()
                print(f"[aca] sandbox {labels['id']} deleted after {time.time() - t0:.0f}s")
            except Exception as e:
                print(f"::warning::sandbox {labels['id']} not deleted: {e}")

    @staticmethod
    def _read(sbx, path: str) -> bytes:
        try:
            return sbx.read_file(path)
        except Exception:
            return b""

    def _wait(self, sbx, timeout_s: int) -> int:
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            r = sbx.exec(f"cat {OUTD}/exit_code 2>/dev/null || true")
            if r.stdout.strip():
                return int(r.stdout.strip())
            time.sleep(10)
        log = self._read(sbx, f"{WORK}/run.log").decode(errors="replace")[-2000:]
        raise self.guard_error(f"agent exceeded {timeout_s // 60} min in sandbox\n{log}")

    def _apply(self, sbx, root: Path) -> None:
        bundle = self._read(sbx, f"{OUTD}/out.bundle")
        if bundle:
            path = root / ".agent-run" / "out.bundle"
            path.write_bytes(bundle)
            git(root, "fetch", "-q", str(path), "HEAD")
            git(root, "merge", "-q", "--ff-only", "FETCH_HEAD")
        patch = self._read(sbx, f"{OUTD}/changes.patch")
        if patch.strip():
            p = subprocess.run(["git", "apply", "--binary", "-"], cwd=root, input=patch, capture_output=True)
            if p.returncode:
                raise RuntimeError(f"applying sandbox changes failed: {p.stderr.decode()[-500:]}")


def env_file(root: Path, token: str, otel: bool = False) -> str:
    """Env for the CLI in the sandbox: token (placeholder unless fallback), the runner's git identity and,
    for Phase 3 telemetry, the OTel file exporter (spans are read back, never exported from the sandbox)."""
    env = {"COPILOT_GITHUB_TOKEN": token, "HOME": "/root"}
    if otel:
        env.update({"COPILOT_OTEL_FILE_EXPORTER_PATH": f"{OUTD}/otel.jsonl",
                    "OTEL_INSTRUMENTATION_GENAI_CAPTURE_CONTENT": "SPAN_ONLY"})
    for key, var in (("user.name", "NAME"), ("user.email", "EMAIL")):
        if value := subprocess.run(["git", "config", key], cwd=root, capture_output=True, text=True).stdout.strip():
            env[f"GIT_AUTHOR_{var}"] = env[f"GIT_COMMITTER_{var}"] = value
    return "".join(f"{k}={shlex.quote(v)}\n" for k, v in env.items())


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True).stdout


# --------------------------------------------------------------------------- probe (spike / setup check)
def probe() -> int:
    """Create one sandbox and prove: Copilot works via proxy-injected token; other hosts are denied."""
    cfg = Config.from_env()
    s = Sandboxes(cfg)
    token = os.environ.get("COPILOT_GITHUB_TOKEN", "")
    secret = None if cfg.token_in_env or not token else s.put_token(token)
    env_token = token if cfg.token_in_env else PLACEHOLDER_TOKEN
    t0 = time.time()
    sbx = s.create({"app": "agent-harness", "run": "probe", "id": uuid.uuid4().hex[:8]}, secret)
    print(f"sandbox ready in {time.time() - t0:.0f}s")
    ok = True
    try:
        checks = {
            "token not in sandbox": ("env | grep -c github_pat_ | grep -v injected || true; "
                                     "env | grep -E 'COPILOT|GH_|GITHUB' | sed 's/=.*/=<set>/'"),
            "example.com denied": "curl -s -o /dev/null -w '%{http_code}' -m 10 https://example.com || echo blocked",
            "api.github.com /user": "curl -s -m 10 https://api.github.com/user | head -c 200",
            "copilot -p": (f"cd /tmp && COPILOT_GITHUB_TOKEN={shlex.quote(env_token)} timeout 180 copilot -p "
                           "'Reply with exactly: SANDBOX_OK' --silent --no-ask-user --no-auto-update "
                           "--disable-builtin-mcps 2>&1 | tail -5"),
        }
        for name, cmd in checks.items():
            r = sbx.exec(cmd)
            out = (r.stdout + r.stderr).strip()
            print(f"== {name} (exit {r.exit_code})\n{out[:800]}")
            if name == "copilot -p" and "SANDBOX_OK" not in out:
                ok = False
        print("== egress decisions\n" + json.dumps(decisions_summary(sbx), indent=1)[:4000])
    finally:
        sbx.delete()
        print(f"sandbox deleted after {time.time() - t0:.0f}s")
    return 0 if ok else 1


if __name__ == "__main__":
    if sys.argv[1:] == ["probe"]:
        sys.exit(probe())
    if sys.argv[1:] == ["cleanup"]:
        cfg = Config.from_env()
        print("deleted", Sandboxes(cfg).delete_labeled({"run": os.environ.get("GITHUB_RUN_ID", "local")}))
        sys.exit(0)
    print(__doc__)
    sys.exit(64)
