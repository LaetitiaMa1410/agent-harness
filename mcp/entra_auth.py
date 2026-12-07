"""Entra ID bearer-token check for the hosted MCP server (mcp/server.py --http with ENTRA_* set).

The server is an OAuth resource server only: clients (MCP Inspector, Copilot CLI, later a Cowork/M365
connector) get a token from Entra for the app registration of infra/terraform/modules/agent-jobs-mcp and
send it as `Authorization: Bearer`. The MCP SDK serves the protected-resource metadata (RFC 9728) that
points them to the Entra tenant.

A token is accepted only if it is a v2 access token of this tenant for this API (aud), not expired,
signed by an Entra key, carries the delegated scope (scp) and the app role (roles). The app role is the
authorization; the service principal also requires assignment, so unassigned users get no token at all.

More tenants: ENTRA_EXTRA_APPS="<tenant>:<client> ..." trusts the app registrations listed there in addition
(e.g. a demo tenant's own registration for a Cowork connector). Each has the same scope and role names and is
checked against its own tenant (issuer, keys, audience). No multi-tenant app, no shared secret.
"""
from __future__ import annotations

import asyncio
import os
import re
from dataclasses import dataclass

import jwt
from mcp.server.auth.provider import AccessToken

SCOPE = "Jobs.Run"
ROLE = "Jobs.Operator"


@dataclass(frozen=True)
class EntraConfig:
    tenant_id: str
    client_id: str
    scope: str = SCOPE
    role: str = ROLE

    @property
    def issuer(self) -> str:
        return f"https://login.microsoftonline.com/{self.tenant_id}/v2.0"

    @property
    def jwks_url(self) -> str:
        return f"https://login.microsoftonline.com/{self.tenant_id}/discovery/v2.0/keys"

    @property
    def audiences(self) -> list[str]:
        return [self.client_id, f"api://{self.client_id}"]

    @property
    def full_scope(self) -> str:
        """Scope as clients request it (and as the resource metadata advertises it)."""
        return f"api://{self.client_id}/{self.scope}"

    @classmethod
    def from_env(cls, env=None) -> "EntraConfig | None":
        env = os.environ if env is None else env
        tenant, client = env.get("ENTRA_TENANT_ID"), env.get("ENTRA_CLIENT_ID")
        if not tenant and not client:
            return None
        if not (tenant and client):
            raise ValueError("set both ENTRA_TENANT_ID and ENTRA_CLIENT_ID")
        return cls(tenant_id=tenant, client_id=client)


GUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def extra_apps(value: str | None) -> list[EntraConfig]:
    """ENTRA_EXTRA_APPS: '<tenant>:<client>' pairs, separated by spaces or commas."""
    configs = []
    for item in re.split(r"[\s,]+", (value or "").strip()):
        if not item:
            continue
        tenant, _, client = item.partition(":")
        if not (GUID.match(tenant) and GUID.match(client)):
            raise ValueError(f"ENTRA_EXTRA_APPS: expected <tenant-guid>:<client-guid>, got {item!r}")
        configs.append(EntraConfig(tenant_id=tenant.lower(), client_id=client.lower()))
    return configs


def check_claims(claims: dict, cfg: EntraConfig, service_scope: str | None = None) -> AccessToken | None:
    """Authorization part of the check (signature, aud, iss and exp are verified by PyJWT before).

    service_scope: the scope the server requires (primary app). Tokens of extra apps are mapped onto it.
    """
    if claims.get("tid") != cfg.tenant_id:
        return None
    if cfg.scope not in (claims.get("scp") or "").split():
        return None
    if cfg.role not in (claims.get("roles") or []):
        return None
    caller = claims.get("preferred_username") or claims.get("upn") or claims.get("email") or claims.get("oid")
    return AccessToken(token="", client_id=claims.get("azp") or claims.get("appid") or "",
                       scopes=[service_scope or cfg.full_scope], expires_at=claims.get("exp"), resource=None,
                       subject=claims.get("oid"),
                       claims={"iss": claims.get("iss"), "tid": claims.get("tid"), "oid": claims.get("oid"),
                               "caller": caller})


class EntraTokenVerifier:
    """mcp TokenVerifier: validates Entra v2 access tokens against the signing keys of their tenant.

    The first config is the primary app (advertised in the resource metadata). The token's unverified tid and
    aud only select which trusted app to check against; everything is then verified for that app.
    """

    def __init__(self, cfg: EntraConfig, extra: list[EntraConfig] | None = None, jwks_clients=None):
        self.cfg = cfg
        self.configs = [cfg] + [c for c in (extra or []) if c != cfg]
        self.jwks = dict(jwks_clients or {})
        for c in self.configs:
            self.jwks.setdefault(c.tenant_id, jwt.PyJWKClient(c.jwks_url, cache_keys=True, lifespan=3600))

    def select(self, token: str) -> EntraConfig | None:
        try:
            unverified = jwt.decode(token, options={"verify_signature": False})
        except jwt.PyJWTError:
            return None
        aud = unverified.get("aud")
        for c in self.configs:
            if unverified.get("tid") == c.tenant_id and aud in c.audiences:
                return c
        return None

    def verify_sync(self, token: str) -> AccessToken | None:
        cfg = self.select(token)
        if cfg is None:
            return None
        try:
            key = self.jwks[cfg.tenant_id].get_signing_key_from_jwt(token).key
            claims = jwt.decode(token, key, algorithms=["RS256"], audience=cfg.audiences,
                                issuer=cfg.issuer, options={"require": ["exp", "iat", "aud", "iss", "tid"]},
                                leeway=60)
        except (jwt.PyJWTError, ValueError):
            return None
        return check_claims(claims, cfg, self.cfg.full_scope)

    async def verify_token(self, token: str) -> AccessToken | None:
        return await asyncio.to_thread(self.verify_sync, token)
