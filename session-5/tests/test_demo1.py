import asyncio
import json
import threading
import time

import httpx
import uvicorn
from agno.tools.mcp import MCPTools
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client

from common import db, tools
from demo1_basic.server import mcp


def run(coro):
    return asyncio.run(coro)


def call(name, **args):
    async def go():
        async with Client(mcp) as c:
            r = await c.call_tool(name, args)
            return r.is_error, r.content[0].text

    return run(go())


def test_server_advertises_tools_resources_and_prompts():
    async def go():
        async with Client(mcp) as c:
            return ({t.name for t in (await c.list_tools()).tools},
                    [str(r.uri) for r in (await c.list_resources()).resources],
                    {p.name for p in (await c.list_prompts()).prompts})

    t, r, p = run(go())
    assert t == {"list_tables", "describe_table", "sales_summary", "get_order", "run_query"}
    assert r == ["schema://sales"] and p == {"analyze_sales"}


def test_tools_return_real_data():
    err, text = call("list_tables")
    assert not err and {"table": "orders", "rows": 400} in json.loads(text)
    err, text = call("sales_summary", group_by="country", top=3)
    rows = json.loads(text)
    assert len(rows) == 3 and rows[0]["revenue"] >= rows[1]["revenue"] >= rows[2]["revenue"]
    err, text = call("get_order", order_id=1)
    order = json.loads(text)
    assert order["id"] == 1 and order["items"] and order["total"] > 0
    assert "No order" in call("get_order", order_id=99999)[1]
    assert "columns" in call("describe_table", table="customers")[1]


def test_revenue_counts_paid_orders_only():
    expected = db.select("SELECT round(sum(i.qty*i.unit_price),2) AS r FROM order_items i JOIN orders o ON o.id=i.order_id WHERE o.status='paid'")[0]["r"]
    total = sum(r["revenue"] for r in tools.sales_summary("segment", 10))
    assert abs(total - expected) < 0.05


def test_run_query_is_read_only_in_four_ways():
    assert "REJECTED" in call("run_query", sql="DELETE FROM orders")[1]
    assert "REJECTED" in call("run_query", sql="SELECT 1; DROP TABLE orders")[1]
    assert "REJECTED" in call("run_query", sql="PRAGMA table_info(orders)")[1]
    assert "SQL ERROR" in call("run_query", sql="SELECT nope FROM orders")[1]
    # bypass the validator: the connection itself still refuses writes and ATTACH
    import sqlite3

    conn = db.readonly_connection()
    for sql in ("DELETE FROM orders", "ATTACH DATABASE ':memory:' AS x", "DROP TABLE orders"):
        try:
            conn.execute(sql)
            assert False, sql
        except sqlite3.DatabaseError:
            pass
    assert db.select("SELECT count(*) AS n FROM orders")[0]["n"] == 400


def test_demo1_has_no_auth_so_anyone_can_read_customer_pii():
    """This is the gap demo 2 closes."""
    _, text = call("run_query", sql="SELECT name, email, phone FROM customers LIMIT 2")
    rows = json.loads(text)
    assert "@example.com" in rows[0]["email"] and rows[0]["phone"].startswith("+1-555")


def serve(port):
    server = uvicorn.Server(uvicorn.Config(mcp.streamable_http_app(host="127.0.0.1"), host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    return server


def test_it_is_a_real_http_server_that_clients_can_use():
    server = serve(8790)
    try:
        url = "http://127.0.0.1:8790/mcp"

        async def plain_client():
            async with Client(streamable_http_client(url, http_client=httpx.AsyncClient())) as c:
                r = await c.call_tool("sales_summary", {"group_by": "segment", "top": 2})
                return {t.name for t in (await c.list_tools()).tools}, json.loads(r.content[0].text)

        names, rows = run(plain_client())
        assert names == {"list_tables", "describe_table", "sales_summary", "get_order", "run_query"} and len(rows) == 2

        async def agno():
            async with MCPTools(url=url, transport="streamable-http", timeout_seconds=15) as m:
                return set(m.functions)

        assert run(agno()) == names  # the Agno client sees the same tools
    finally:
        server.should_exit = True
