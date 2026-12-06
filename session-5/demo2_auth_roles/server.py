"""Demo 2 - the same sales MCP server, now with login and roles.

Run it:   python -m demo2_auth_roles.server [--port 8000]       (HTTP: http://127.0.0.1:8000/mcp)

Four layers keep a caller in bounds:
  1. Transport auth   no valid token -> HTTP 401 before any tool code runs
  2. Scope check      each tool demands one scope; the role decides which scopes a caller holds
  3. Data masking     SQLite's authorizer hides PII columns from roles without `pii:read`, even inside run_query
  4. Audit            every call (allowed or denied) is recorded in audit.db

Roles:  viewer  - sales summaries and order lookups
        analyst - + customer profiles (PII masked) and read-only SQL (PII columns read as NULL)
        admin   - + real PII, change order status, read the audit log
"""
import argparse
import os
import sys
from typing import Literal

import uvicorn
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer

from common import audit, db, tools
from common.guard import caller, requires
from demo2_auth_roles.auth import PII_COLUMNS, JwtVerifier

HOST, PORT = "127.0.0.1", 8000


PUBLIC_URL = os.environ.get("MCP_PUBLIC_URL", f"http://{HOST}:{PORT}")  # what clients see; set it behind a proxy

mcp = MCPServer(
    "sales-data-secure",
    instructions=("Sales database with role-based access. Call whoami to see your role and permissions. "
                  "If a tool says permission denied, tell the user which role is needed instead of retrying."),
    token_verifier=JwtVerifier(),
    auth=AuthSettings(issuer_url=PUBLIC_URL, resource_server_url=f"{PUBLIC_URL}/mcp", required_scopes=["sales:read"],
                      validate_token_resource=False),  # our JwtVerifier already checks iss/aud/exp itself
)


def mask_email(email: str) -> str:
    name, _, domain = email.partition("@")
    return f"{name[:1]}***@{domain}"


def mask_phone(phone: str) -> str:
    return phone[:-2].translate({ord(c): "*" for c in "0123456789"}) + phone[-2:]


# ---- tools ------------------------------------------------------------------------------------
@mcp.tool()
def whoami() -> str:
    """Who am I, what is my role, and which permissions do I hold?"""
    user, role, scopes = caller()
    audit.record(user, role, "whoami", {}, "ok")
    return tools.as_text({"user": user, "role": role, "scopes": sorted(scopes)})


@mcp.tool()
@requires("sales:read")
def list_tables() -> str:
    """List every table in the sales database with its row count."""
    return tools.as_text(tools.list_tables())


@mcp.tool()
@requires("sales:read")
def sales_summary(group_by: Literal["country", "segment", "category", "month"] = "country", top: int = 10) -> str:
    """Revenue (paid orders only) and order counts, grouped by country, segment, product category or month."""
    return tools.as_text(tools.sales_summary(group_by, top))


@mcp.tool()
@requires("sales:read")
def get_order(order_id: int) -> str:
    """One order with its line items and total (customer shown by id only)."""
    return tools.as_text(tools.get_order(order_id))


@mcp.tool()
@requires("customers:read")
def get_customer(customer_id: int) -> str:
    """A customer profile. Email and phone are masked unless your role may see personal data."""
    rows = db.select("SELECT id, name, email, phone, country, segment, created_at FROM customers WHERE id = ?", (customer_id,))
    if not rows:
        return f"No customer {customer_id}."
    row = rows[0]
    if "pii:read" not in caller()[2]:
        row["email"], row["phone"] = mask_email(row["email"]), mask_phone(row["phone"])
    return tools.as_text(row)


@mcp.tool()
@requires("sql:read")
def run_query(sql: str) -> str:
    """Run ONE read-only SELECT. At most 50 rows. Personal-data columns (customers.email, customers.phone)
    read as NULL unless your role may see personal data."""
    hidden = frozenset() if "pii:read" in caller()[2] else PII_COLUMNS
    return tools.as_text(tools.run_query(sql, hidden))


@mcp.tool()
@requires("orders:write")
def update_order_status(order_id: int, status: Literal["paid", "refunded", "cancelled"]) -> str:
    """Change an order's status. Admin only; recorded in the audit log."""
    conn = db.write_connection()
    try:
        cur = conn.execute("UPDATE orders SET status = ? WHERE id = ?", (status, order_id))
        conn.commit()
    finally:
        conn.close()
    return f"Order {order_id} set to {status}." if cur.rowcount else f"No order {order_id}."


@mcp.tool()
@requires("audit:read")
def view_audit_log(limit: int = 20) -> str:
    """The most recent tool calls (who, role, tool, outcome). Admin only."""
    return tools.as_text(audit.recent(limit))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=HOST)
    ap.add_argument("--port", type=int, default=PORT)
    a = ap.parse_args()
    print(f"sales-data-secure MCP server on http://{a.host}:{a.port}/mcp  (bearer token required)", file=sys.stderr)
    uvicorn.run(mcp.streamable_http_app(host=a.host), host=a.host, port=a.port, log_level="info")


if __name__ == "__main__":
    main()
