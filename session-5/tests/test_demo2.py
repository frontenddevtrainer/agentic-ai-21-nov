import asyncio
import json
import threading
import time

import httpx
import jwt
import pytest
import uvicorn
from agno.tools.mcp import MCPTools
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client

from common import db
from demo2_auth_roles import audit
from demo2_auth_roles.auth import AUDIENCE, ISSUER, SCOPES, issue_token
from demo2_auth_roles.server import mcp

PORT = 8791
URL = f"http://127.0.0.1:{PORT}/mcp"
ALL_TOOLS = {"whoami", "list_tables", "sales_summary", "get_order", "get_customer", "run_query", "update_order_status", "view_audit_log"}


@pytest.fixture(scope="module", autouse=True)
def server():
    s = uvicorn.Server(uvicorn.Config(mcp.streamable_http_app(host="127.0.0.1"), host="127.0.0.1", port=PORT, log_level="warning"))
    threading.Thread(target=s.run, daemon=True).start()
    for _ in range(100):
        if s.started:
            break
        time.sleep(0.05)
    yield
    s.should_exit = True


def tok(role="viewer", user="u", hours=1):
    return issue_token(user, role, hours)


def call(token, name, **args):
    async def go():
        http = httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"})
        async with Client(streamable_http_client(URL, http_client=http)) as c:
            r = await c.call_tool(name, args)
            return r.is_error, r.content[0].text

    return asyncio.run(go())


# ---- layer 1: transport authentication -----------------------------------------------------------
def post(headers):
    return httpx.post(URL, json={"jsonrpc": "2.0", "id": 1, "method": "ping"}, headers={"Accept": "application/json, text/event-stream", **headers})


def test_no_token_is_401_with_a_challenge():
    r = post({})
    assert r.status_code == 401 and "bearer" in r.headers.get("www-authenticate", "").lower()


def test_bad_tokens_are_rejected():
    secret = "test-secret-test-secret-test-secret-123"
    now = int(time.time())
    good = {"sub": "x", "role": "admin", "iss": ISSUER, "aud": AUDIENCE, "iat": now, "exp": now + 600}
    cases = {
        "garbage": "not-a-jwt",
        "expired": issue_token("bob", "analyst", hours=-1),
        "wrong secret": jwt.encode(good, "another-secret-another-secret-12345", algorithm="HS256"),
        "wrong audience": jwt.encode({**good, "aud": "other-api"}, secret, algorithm="HS256"),
        "wrong issuer": jwt.encode({**good, "iss": "someone-else"}, secret, algorithm="HS256"),
        "unknown role": jwt.encode({**good, "role": "superuser"}, secret, algorithm="HS256"),
        "alg none": jwt.encode(good, None, algorithm="none"),
    }
    for label, token in cases.items():
        assert post({"Authorization": f"Bearer {token}"}).status_code == 401, label
    assert post({"Authorization": f"Bearer {tok('viewer')}"}).status_code != 401


# ---- layer 2: roles and scopes ---------------------------------------------------------------------
def test_all_tools_are_listed_and_whoami_reports_the_role():
    async def go():
        http = httpx.AsyncClient(headers={"Authorization": f"Bearer {tok('analyst', 'bob')}"})
        async with Client(streamable_http_client(URL, http_client=http)) as c:
            return {t.name for t in (await c.list_tools()).tools}

    assert asyncio.run(go()) == ALL_TOOLS
    err, text = call(tok("analyst", "bob"), "whoami")
    who = json.loads(text)
    assert not err and who["user"] == "bob" and who["role"] == "analyst" and who["scopes"] == sorted(SCOPES["analyst"])


def test_permission_matrix():
    matrix = [  # (tool, args, roles that may call it)
        ("sales_summary", {"group_by": "country", "top": 3}, {"viewer", "analyst", "admin"}),
        ("get_order", {"order_id": 1}, {"viewer", "analyst", "admin"}),
        ("get_customer", {"customer_id": 3}, {"analyst", "admin"}),
        ("run_query", {"sql": "SELECT count(*) AS n FROM orders"}, {"analyst", "admin"}),
        ("update_order_status", {"order_id": 1, "status": "paid"}, {"admin"}),
        ("view_audit_log", {}, {"admin"}),
    ]
    for name, args, allowed in matrix:
        for role in ("viewer", "analyst", "admin"):
            err, text = call(tok(role, f"u-{role}"), name, **args)
            assert (not err) == (role in allowed), f"{role} -> {name}: {text}"
            if err:
                assert "Permission denied" in text and role in text


def test_a_token_cannot_grant_itself_extra_scopes():
    secret = "test-secret-test-secret-test-secret-123"
    now = int(time.time())
    forged = jwt.encode({"sub": "mallory", "role": "viewer", "scopes": ["orders:write", "pii:read"], "scope": "orders:write",
                         "iss": ISSUER, "aud": AUDIENCE, "iat": now, "exp": now + 600}, secret, algorithm="HS256")
    assert "scopes" in json.loads(call(forged, "whoami")[1]) and json.loads(call(forged, "whoami")[1])["scopes"] == ["sales:read"]
    assert call(forged, "update_order_status", order_id=1, status="cancelled")[0] is True


# ---- layer 3: data masking -------------------------------------------------------------------------------
def test_analyst_sees_masked_pii_and_admin_sees_real_values():
    real = db.select("SELECT email, phone FROM customers WHERE id = 3")[0]
    analyst = json.loads(call(tok("analyst"), "get_customer", customer_id=3)[1])
    admin = json.loads(call(tok("admin"), "get_customer", customer_id=3)[1])
    assert admin["email"] == real["email"] and admin["phone"] == real["phone"]
    assert analyst["email"] != real["email"] and "***" in analyst["email"] and analyst["email"].endswith("@example.com")
    assert "*" in analyst["phone"] and analyst["phone"][-2:] == real["phone"][-2:]
    assert analyst["name"] == admin["name"]  # non-PII fields are the same


def test_sql_cannot_be_used_to_dodge_the_masking():
    for sql in ("SELECT email, phone FROM customers LIMIT 2",
                "SELECT * FROM customers LIMIT 2",
                "SELECT c.email AS e FROM orders o JOIN customers c ON c.id=o.customer_id LIMIT 2",
                "SELECT substr(email, 1, 3) AS s FROM customers LIMIT 2",
                "WITH x AS (SELECT * FROM customers) SELECT email FROM x LIMIT 2"):
        rows = json.loads(call(tok("analyst"), "run_query", sql=sql)[1])
        assert rows and all(v is None for r in rows for k, v in r.items() if k in ("email", "phone", "e", "s")), sql
    admin_rows = json.loads(call(tok("admin"), "run_query", sql="SELECT email FROM customers LIMIT 1")[1])
    assert "@example.com" in admin_rows[0]["email"]
    star = json.loads(call(tok("analyst"), "run_query", sql="SELECT * FROM customers LIMIT 1")[1])[0]
    assert star["name"] and star["email"] is None  # the rest of the row is still useful


def test_sql_attacks_are_blocked_for_every_role():
    for role in ("analyst", "admin"):
        for sql in ("DELETE FROM orders", "SELECT 1; DROP TABLE orders", "PRAGMA table_info(orders)",
                    "ATTACH DATABASE '/etc/passwd' AS x", "SELECT * FROM audit_log"):
            _, text = call(tok(role), "run_query", sql=sql)
            assert text.startswith(("REJECTED", "SQL ERROR")), (role, sql, text)
    assert db.select("SELECT count(*) AS n FROM orders")[0]["n"] == 400


# ---- writes and audit -----------------------------------------------------------------------------------------
def test_admin_write_persists_and_is_audited():
    before = db.select("SELECT status FROM orders WHERE id = 5")[0]["status"]
    new = "cancelled" if before != "cancelled" else "paid"
    assert not call(tok("admin", "carol"), "update_order_status", order_id=5, status=new)[0]
    assert db.select("SELECT status FROM orders WHERE id = 5")[0]["status"] == new
    call(tok("viewer", "alice"), "update_order_status", order_id=5, status=before)  # denied, so unchanged
    assert db.select("SELECT status FROM orders WHERE id = 5")[0]["status"] == new

    log = json.loads(call(tok("admin", "carol"), "view_audit_log", limit=10)[1])
    outcomes = [(r["user"], r["tool"], r["outcome"]) for r in log]
    assert ("carol", "update_order_status", "ok") in outcomes
    assert any(u == "alice" and t == "update_order_status" and o.startswith("DENIED") for u, t, o in outcomes)
    assert db.select("SELECT name FROM sqlite_master WHERE name = 'audit_log'") == []  # not in the queryable database
    assert audit.recent(1)


# ---- Agno ----------------------------------------------------------------------------------------------------------
def test_agno_connects_with_a_token_and_sees_the_tools():
    async def go(token):
        async with MCPTools(url=URL, transport="streamable-http", headers={"Authorization": f"Bearer {token}"}, timeout_seconds=15) as m:
            return set(m.functions)

    assert asyncio.run(go(tok("viewer", "alice"))) == ALL_TOOLS
