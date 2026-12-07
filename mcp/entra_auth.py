"""Entra ID bearer-token check for the hosted MCP server (mcp/server.py --http with ENTRA_* set).

The server is an OAuth resource server only: clients (MCP Inspector, Copilot CLI, later a Cowork/M365
connector) get a token from Entra for the app registration of infra/terraform/modules/agent-jobs-mcp and
send it as `Authorization: Bearer`. The MCP SDK serves the protected-resource metadata (RFC 9728) that
points them to the Entra tenant.

A token is accepted only if it is a v2 access token of this tenant for this API (aud), not expired,
signed by an Entra key, carries the delegated scope (scp) and the app role (roles). The app role is the
authorization; the service principal also requires assignment, so unassigned users get no token at all.
"""
from __future__ import annotations

import asyncio
import os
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


def check_claims(claims: dict, cfg: EntraConfig) -> AccessToken | None:
    """Authorization part of the check (signature, aud, iss and exp are verified by PyJWT before)."""
    if claims.get("tid") != cfg.tenant_id:
        return None
    if cfg.scope not in (claims.get("scp") or "").split():
        return None
    if cfg.role not in (claims.get("roles") or []):
        return None
    caller = claims.get("preferred_username") or claims.get("upn") or claims.get("email") or claims.get("oid")
    return AccessToken(token="", client_id=claims.get("azp") or claims.get("appid") or "", scopes=[cfg.full_scope],
                       expires_at=claims.get("exp"), resource=None, subject=claims.get("oid"),
                       claims={"iss": claims.get("iss"), "oid": claims.get("oid"), "caller": caller})


class EntraTokenVerifier:
    """mcp TokenVerifier: validates Entra v2 access tokens against the tenant's signing keys."""

    def __init__(self, cfg: EntraConfig, jwks_client=None):
        self.cfg = cfg
        self.jwks = jwks_client or jwt.PyJWKClient(cfg.jwks_url, cache_keys=True, lifespan=3600)

    def verify_sync(self, token: str) -> AccessToken | None:
        try:
            key = self.jwks.get_signing_key_from_jwt(token).key
            claims = jwt.decode(token, key, algorithms=["RS256"], audience=self.cfg.audiences,
                                issuer=self.cfg.issuer, options={"require": ["exp", "iat", "aud", "iss", "tid"]},
                                leeway=60)
        except (jwt.PyJWTError, ValueError):
            return None
        return check_claims(claims, self.cfg)

    async def verify_token(self, token: str) -> AccessToken | None:
        return await asyncio.to_thread(self.verify_sync, token)
