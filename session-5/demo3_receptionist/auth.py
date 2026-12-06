"""Roles for the office server. Same JWT machinery as demo 2, different role table and audience,
so a demo 2 token is useless here (and vice versa)."""
from demo2_auth_roles.auth import JwtVerifier, issue_token as _issue

AUDIENCE = "office-mcp"

_VISITOR = ["directory:public", "rooms:read", "visitors:self"]
_EMPLOYEE = _VISITOR + ["directory:read", "rooms:book", "visitors:register", "packages:own", "tickets:report", "notifications:own"]
SCOPES = {
    "visitor": _VISITOR,
    "employee": _EMPLOYEE,
    "receptionist": _EMPLOYEE + ["directory:contact", "visitors:manage", "bookings:manage", "packages:manage", "tickets:manage", "audit:read"],
}
USERS = {"kiosk": "visitor", "dana": "employee", "riley": "receptionist"}  # demo accounts (dana and riley are also staff rows)

PERSONAS = {
    "kiosk": "Lobby kiosk (visitor)",
    "dana": "Dana Whitfield (employee)",
    "riley": "Riley Chen (receptionist)",
}


def issue_token(user: str, role: str | None = None, hours: float = 8) -> str:
    return _issue(user, role or USERS[user], hours, scopes=SCOPES, audience=AUDIENCE)


def verifier() -> JwtVerifier:
    return JwtVerifier(SCOPES, AUDIENCE)
