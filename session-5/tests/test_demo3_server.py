import asyncio
import json
import threading
import time
from datetime import date, timedelta

import httpx
import pytest
import uvicorn
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client

from common import audit
from demo2_auth_roles.auth import issue_token as sales_token
from demo3_receptionist import data
from demo3_receptionist.auth import SCOPES, issue_token
from demo3_receptionist.server import mcp

PORT = 8792
URL = f"http://127.0.0.1:{PORT}/mcp"
TODAY = date.today().isoformat()
TOMORROW = (date.today() + timedelta(days=1)).isoformat()
KIOSK, DANA, RILEY = (issue_token(u) for u in ("kiosk", "dana", "riley"))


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


def call(token, tool, /, **args):
    async def go():
        http = httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"})
        async with Client(streamable_http_client(URL, http_client=http)) as c:
            r = await c.call_tool(tool, args)
            return r.is_error, r.content[0].text

    return asyncio.run(go())


def ok(token, tool, /, **args):
    err, text = call(token, tool, **args)
    assert not err, text
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def denied(token, tool, /, **args):
    err, text = call(token, tool, **args)
    assert err, f"{tool} unexpectedly allowed"
    return text


def test_authentication():
    body = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    h = {"Accept": "application/json, text/event-stream"}
    assert httpx.post(URL, json=body, headers=h).status_code == 401
    assert httpx.post(URL, json=body, headers={**h, "Authorization": f"Bearer {sales_token('bob', 'analyst')}"}).status_code == 401  # other server's token
    assert httpx.post(URL, json=body, headers={**h, "Authorization": f"Bearer {issue_token('dana', hours=-1)}"}).status_code == 401
    assert httpx.post(URL, json=body, headers={**h, "Authorization": f"Bearer {DANA}"}).status_code != 401


def test_role_matrix():
    cases = [  # tool, args, roles allowed
        ("whoami", {}, "kiosk dana riley"),
        ("find_staff", {"query": "sam"}, "kiosk dana riley"),
        ("list_rooms", {}, "kiosk dana riley"),
        ("room_availability", {"room_name": "Aurora"}, "kiosk dana riley"),
        ("check_in_visitor", {"name": "Nobody Here"}, "kiosk dana riley"),
        ("book_room", {"room_name": "Ember", "start": "17:00", "end": "17:30", "title": "x"}, "dana riley"),
        ("my_bookings", {}, "dana riley"),
        ("list_visitors", {}, "dana riley"),
        ("register_visitor", {"name": "A B", "company": "C", "expected_time": "10:00"}, "dana riley"),
        ("my_packages", {}, "dana riley"),
        ("my_notifications", {}, "dana riley"),
        ("report_issue", {"category": "it", "description": "x"}, "dana riley"),
        ("list_tickets", {}, "dana riley"),
        ("check_out_visitor", {"name": "Fatima Noor"}, "riley"),
        ("list_packages", {}, "riley"),
        ("log_package", {"recipient": "sam", "carrier": "DHL"}, "riley"),
        ("mark_package_collected", {"package_id": 1}, "riley"),
        ("update_ticket", {"ticket_id": 1, "status": "resolved"}, "riley"),
        ("view_audit_log", {}, "riley"),
    ]
    tokens = {"kiosk": KIOSK, "dana": DANA, "riley": RILEY}
    for name, args, allowed in cases:
        for who, tok in tokens.items():
            err, text = call(tok, name, **args)
            if who in allowed.split():
                assert "Permission denied" not in text, f"{who} should be allowed {name}: {text}"
            else:
                assert err and "Permission denied" in text, f"{who} should be denied {name}: {text}"


def test_directory_fields_depend_on_role():
    kiosk, dana, riley = (ok(t, "find_staff", query="sam")[0] for t in (KIOSK, DANA, RILEY))
    assert set(kiosk) == {"username", "name", "title", "department", "desk", "status"}
    assert dana["email"] == "sam@helio.example" and dana["ext"] and "mobile" not in dana
    assert riley["mobile"].startswith("+1-555")
    assert ok(KIOSK, "find_staff", query="zzzz") == "Nobody matches 'zzzz'."


def test_kiosk_check_in_notifies_the_host_once():
    res = ok(KIOSK, "check_in_visitor", name="mei tanaka")  # case-insensitive
    assert res["badge"].startswith("V-") and "Dana Whitfield" in res["host"]
    notes = ok(DANA, "my_notifications")
    assert len(notes) == 1 and "Mei Tanaka" in notes[0]["message"]
    assert ok(DANA, "my_notifications") == "No new notifications."
    assert "can't find" in ok(KIOSK, "check_in_visitor", name="Mei Tanaka")  # already in -> no second badge
    assert "can't find" in ok(KIOSK, "check_in_visitor", name="Random Person")
    assert "Mei Tanaka" in ok(RILEY, "list_visitors", status="checked_in").__str__()


def test_visitor_visibility_and_registration_rules():
    mine = ok(DANA, "list_visitors")
    assert [v["name"] for v in mine] == ["Mei Tanaka"]               # employees see only their own guests
    assert len(ok(RILEY, "list_visitors")) == 4                       # the receptionist sees all
    # an employee cannot register a guest for someone else, even by asking
    ok(DANA, "register_visitor", name="Zed Zhou", company="Z", expected_time="11:15", host="sam")
    assert [v["host_username"] for v in ok(RILEY, "list_visitors") if v["name"] == "Zed Zhou"] == ["dana"]  # host forced to the caller
    ok(RILEY, "register_visitor", name="Yan Yu", company="Y", expected_time="12:00", host="sam")
    assert [v["host_username"] for v in ok(RILEY, "list_visitors") if v["name"] == "Yan Yu"] == ["sam"]
    assert "No staff member" in denied(RILEY, "register_visitor", name="Q", company="Q", expected_time="12:00", host="ghost")
    assert "not a time" in denied(DANA, "register_visitor", name="Q", company="Q", expected_time="noon")


def test_room_booking_rules():
    booked = ok(DANA, "book_room", room_name="aurora", start="11:00", end="12:00", title="Design review")
    assert booked["room"] == "Aurora"
    assert "already booked" in denied(DANA, "book_room", room_name="Aurora", start="11:30", end="12:30", title="Clash")
    ok(DANA, "book_room", room_name="Aurora", start="12:00", end="13:00", title="Back to back is fine")
    assert "08:00-19:00" in denied(DANA, "book_room", room_name="Ember", start="06:00", end="07:00", title="Early")
    assert "No room called" in denied(DANA, "book_room", room_name="Zeta", start="10:00", end="11:00", title="x")
    assert "in the past" in denied(DANA, "book_room", room_name="Ember", start="10:00", end="11:00", title="x", day="2020-01-01")
    avail = ok(DANA, "room_availability", room_name="Aurora", day=TODAY)
    assert {"09:00", "11:00", "12:00", "14:00"} <= {b["start"] for b in avail["booked"]}
    # cancelling: own yes, other people's no, receptionist any
    assert "cancelled" in ok(DANA, "cancel_booking", booking_id=booked["booking_id"])
    sam_booking = data.rows("SELECT id FROM bookings WHERE booked_by = 'sam'")[0]["id"]
    assert "only cancel your own" in denied(DANA, "cancel_booking", booking_id=sam_booking)
    assert "cancelled" in ok(RILEY, "cancel_booking", booking_id=sam_booking)


def test_packages_and_tickets():
    assert {p["carrier"] for p in ok(DANA, "my_packages")} == {"FedEx", "Amazon"}
    assert "notified" in ok(RILEY, "log_package", recipient="dana", carrier="DHL")
    assert "DHL" in ok(DANA, "my_notifications")[0]["message"]
    assert len(ok(DANA, "my_packages")) == 3
    assert "collected" in ok(RILEY, "mark_package_collected", package_id=1)
    assert len(ok(RILEY, "list_packages")) == 3  # 4 waiting after logging DHL - the one collected

    assert [t["reported_by"] for t in ok(DANA, "list_tickets")] == ["dana"]  # staff see their own tickets
    assert len(ok(RILEY, "list_tickets")) == 2
    assert "Ticket #3" in ok(DANA, "report_issue", category="cleaning", description="Spill in the kitchen")
    assert "resolved" in ok(RILEY, "update_ticket", ticket_id=3, status="resolved")
    assert ok(RILEY, "list_tickets", status="resolved")[0]["id"] == 3


def test_audit_log_records_denials_and_is_receptionist_only():
    denied(KIOSK, "book_room", room_name="Ember", start="10:00", end="11:00", title="x")
    ok(DANA, "book_room", room_name="Ember", start="10:00", end="11:00", title="y")
    log = ok(RILEY, "view_audit_log")
    assert any(r["user"] == "kiosk" and r["tool"] == "book_room" and r["outcome"].startswith("DENIED") for r in log)
    assert any(r["user"] == "dana" and r["tool"] == "book_room" and r["outcome"] == "ok" for r in log)
    assert "Permission denied" in denied(DANA, "view_audit_log")
    assert audit.recent(1)
