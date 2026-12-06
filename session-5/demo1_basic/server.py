"""Demo 1 - a basic MCP server over SQLite (no auth).

Run it:   python -m demo1_basic.server [--port 8100]      ->  http://127.0.0.1:8100/mcp
          (a normal web server: start it once, then point any MCP client at the URL)

An MCP server offers three kinds of things to an AI client:
  tools      functions the model can call          (list_tables, run_query, sales_summary, ...)
  resources  data the client can read              (schema://sales)
  prompts    reusable prompt templates             (analyze_sales)

Transport: streamable HTTP. (MCP also has "stdio", where the client launches the server as a subprocess; HTTP is easier to
start, inspect and share, and it is what demos 2 and 3 need for login tokens.)
"""
import argparse
import sys
from typing import Literal

import uvicorn
from mcp.server.mcpserver import MCPServer

from common import db, tools

mcp = MCPServer(
    "sales-data",
    instructions=(
        "Read-only access to a company sales database (customers, products, orders, order_items). "
        "Revenue means paid orders only. Prefer sales_summary for common questions; use run_query for the rest."
    ),
)


@mcp.tool()
def list_tables() -> str:
    """List every table in the sales database with its row count."""
    return tools.as_text(tools.list_tables())


@mcp.tool()
def describe_table(table: str) -> str:
    """Show the columns and types of one table (e.g. 'orders')."""
    return tools.as_text(tools.describe_table(table))


@mcp.tool()
def sales_summary(group_by: Literal["country", "segment", "category", "month"] = "country", top: int = 10) -> str:
    """Revenue (paid orders only) and order counts, grouped by country, segment, product category or month."""
    return tools.as_text(tools.sales_summary(group_by, top))


@mcp.tool()
def get_order(order_id: int) -> str:
    """One order with its line items and total."""
    return tools.as_text(tools.get_order(order_id))


@mcp.tool()
def run_query(sql: str) -> str:
    """Run ONE read-only SELECT against the sales database. At most 50 rows come back.
    On an error the message says what to fix, so you can correct the SQL and retry."""
    return tools.as_text(tools.run_query(sql))


@mcp.resource("schema://sales")
def schema() -> str:
    """The CREATE TABLE statements for the sales database."""
    return db.SCHEMA.strip()


@mcp.prompt()
def analyze_sales(question: str) -> str:
    """A ready-made prompt that tells the model how to analyse sales data with these tools."""
    return (
        "You are a sales analyst. Use list_tables / describe_table before writing SQL, prefer sales_summary "
        f"for standard breakdowns, and cite the numbers you used.\n\nQuestion: {question}"
    )


HOST, PORT = "127.0.0.1", 8100


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=HOST)
    ap.add_argument("--port", type=int, default=PORT)
    a = ap.parse_args()
    print(f"sales-data MCP server on http://{a.host}:{a.port}/mcp  (no auth - demo 2 adds it)", file=sys.stderr)
    uvicorn.run(mcp.streamable_http_app(host=a.host), host=a.host, port=a.port, log_level="info")


if __name__ == "__main__":
    main()
