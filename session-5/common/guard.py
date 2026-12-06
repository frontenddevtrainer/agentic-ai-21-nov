"""Per-tool authorisation shared by the secured servers (demos 2 and 3)."""
import functools
from typing import Callable

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.mcpserver.exceptions import ToolError

from common import audit


def caller() -> tuple[str, str, set[str]]:
    """(user, role, scopes) of the authenticated caller."""
    t = get_access_token()
    if t is None:  # cannot happen over HTTP (the 401 comes first); guards misuse over stdio
        raise ToolError("Not authenticated.")
    return t.client_id, (t.claims or {}).get("role", "?"), set(t.scopes)


def requires(scope: str) -> Callable:
    """Decorator: check the caller holds `scope`, and audit the call either way."""

    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            user, role, scopes = caller()
            if scope not in scopes:
                audit.record(user, role, fn.__name__, kwargs, f"DENIED (needs {scope})")
                raise ToolError(f"Permission denied: the '{role}' role cannot use {fn.__name__} (requires scope '{scope}').")
            try:
                result = fn(*args, **kwargs)
            except ToolError:
                audit.record(user, role, fn.__name__, kwargs, "REFUSED")
                raise
            except Exception as e:
                audit.record(user, role, fn.__name__, kwargs, f"ERROR {type(e).__name__}")
                raise
            audit.record(user, role, fn.__name__, kwargs, "ok")
            return result

        return wrapper

    return deco
