"""Who is calling, and what may they do?

Authentication  - a signed token (JWT) in the `Authorization: Bearer ...` header proves the caller's identity.
Authorization   - the server maps the caller's ROLE to SCOPES, and every tool demands one scope.

Design points worth discussing in class:
  * The server derives scopes from the role itself. A token can't grant itself extra powers: any `scopes`
    claim inside it is ignored, and the role claim only counts because the signature proves we issued it.
  * Tokens expire, and are bound to this server with `iss` and `aud`.
  * HS256 with a shared secret is fine for a demo. In production use asymmetric keys (RS256/ES256) or a real
    identity provider (OAuth 2.1 / OIDC), plus HTTPS, plus a way to revoke tokens.
"""
import os
import time

import jwt
from mcp.server.auth.provider import AccessToken

ISSUER = "sales-mcp-demo"
AUDIENCE = "sales-mcp"

SCOPES = {
    "viewer": ["sales:read"],
    "analyst": ["sales:read", "customers:read", "sql:read"],
    "admin": ["sales:read", "customers:read", "sql:read", "pii:read", "orders:write", "audit:read"],
}
USERS = {"alice": "viewer", "bob": "analyst", "carol": "admin"}  # demo accounts for issue_token

PII_COLUMNS = frozenset({("customers", "email"), ("customers", "phone")})


def _secret() -> str:
    secret = os.environ.get("MCP_JWT_SECRET", "hkfhaslhfkhfkjhskfahkfgkahjewgrjkhrgqwjrhqfwghfeqwrfr")
    if len(secret) < 32:
        raise RuntimeError("Set MCP_JWT_SECRET (at least 32 characters) in .env - see .env.example.")
    return secret


def issue_token(user: str, role: str, hours: float = 8, *, scopes: dict = SCOPES, audience: str = AUDIENCE) -> str:
    if role not in scopes:
        raise ValueError(f"unknown role {role!r}; choose from {sorted(scopes)}")
    now = int(time.time())
    claims = {"sub": user, "role": role, "iss": ISSUER, "aud": audience, "iat": now, "exp": now + int(hours * 3600)}
    return jwt.encode(claims, _secret(), algorithm="HS256")


class JwtVerifier:
    """Plugged into the MCP server as its token_verifier; called for every HTTP request.
    Each server passes its own role->scope table and audience, so a token for one server is useless on another."""

    def __init__(self, scopes: dict = SCOPES, audience: str = AUDIENCE):
        self.scopes, self.audience = scopes, audience

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            claims = jwt.decode(
                token, _secret(), algorithms=["HS256"], audience=self.audience, issuer=ISSUER,
                options={"require": ["exp", "sub", "iss", "aud"]},
            )
        except jwt.PyJWTError:
            return None  # bad signature, expired, wrong audience/issuer, malformed ... -> 401
        role = claims.get("role")
        if role not in self.scopes:
            return None
        return AccessToken(
            token=token,
            client_id=str(claims["sub"]),
            scopes=list(self.scopes[role]),  # from OUR table, never from the token
            expires_at=int(claims["exp"]),
            claims={"role": role},
        )