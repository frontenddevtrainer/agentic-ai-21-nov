"""Demo 3 - the office MCP server: what a receptionist team needs, with roles.

  python -m demo3_receptionist.server [--port 8001]      -> http://127.0.0.1:8001/mcp (bearer token required)

Same four layers as demo 2 (token, scope per tool, field-level masking, audit), applied to office data:

  visitor       lobby kiosk: find who to see, see rooms, check in an expected visit
  employee      + book rooms, register guests, own packages/notifications, report issues, staff email + extension
  receptionist  + manage every visitor/booking/package/ticket, staff mobile numbers, audit log
"""
import argparse
import os
import sys
import threading
import time
from datetime import date, datetime
from typing import Literal

import httpx
import uvicorn
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from common import audit, tools
from common.guard import caller, requires
from demo3_receptionist import data
from demo3_receptionist.auth import verifier

HOST, PORT = "127.0.0.1", 8001
PUBLIC_URL = os.environ.get("OFFICE_MCP_PUBLIC_URL", f"http://{HOST}:{PORT}")
OPEN, CLOSE = "08:00", "19:00"

mcp = MCPServer(
    "office-desk",
    instructions=("Office front-desk system. Call whoami to see your role. If a tool says permission denied, "
                  "tell the person which role is needed (or to ask the front desk) instead of retrying."),
    token_verifier=verifier(),
    auth=AuthSettings(issuer_url=PUBLIC_URL, resource_server_url=f"{PUBLIC_URL}/mcp", required_scopes=["rooms:read"],
                      validate_token_resource=False),  # verifier checks iss/aud/exp itself
)


def out(obj) -> str:
    return tools.as_text(obj)


def today() -> str:
    return date.today().isoformat()


def parse_day(day: str | None) -> str:
    try:
        return date.fromisoformat(day).isoformat() if day else today()
    except ValueError:
        raise ToolError(f"'{day}' is not a date; use YYYY-MM-DD.")


def parse_time(t: str) -> str:
    try:
        return datetime.strptime(t, "%H:%M").strftime("%H:%M")
    except ValueError:
        raise ToolError(f"'{t}' is not a time; use 24-hour HH:MM, for example 14:30.")


def staff(username: str) -> dict | None:
    r = data.rows("SELECT * FROM staff WHERE username = ?", (username,))
    return r[0] if r else None


def notify(username: str, message: str) -> None:
    data.run("INSERT INTO notifications (username, message) VALUES (?,?)", (username, message))


def room(name: str) -> dict:
    r = data.rows("SELECT * FROM rooms WHERE lower(name) = lower(?)", (name.strip(),))
    if not r:
        names = ", ".join(x["name"] for x in data.rows("SELECT name FROM rooms"))
        raise ToolError(f"No room called '{name}'. Rooms: {names}.")
    return r[0]


# ---- identity -------------------------------------------------------------------------------
@mcp.tool()
def whoami() -> str:
    """Who am I, what is my role, and which permissions do I hold?"""
    user, role, scopes = caller()
    audit.record(user, role, "whoami", {}, "ok")
    return out({"user": user, "role": role, "scopes": sorted(scopes)})


# ---- directory ------------------------------------------------------------------------------------
@mcp.tool()
@requires("directory:public")
def find_staff(query: str) -> str:
    """Find staff by name, title, department or username. Visitors see name, title, department, desk and whether the
    person is in the office; staff also see email and extension; the receptionist also sees mobile numbers."""
    q = f"%{query.strip().lower()}%"
    people = data.rows("SELECT * FROM staff WHERE lower(name) LIKE ? OR lower(title) LIKE ? OR lower(department) LIKE ? OR username = ?",
                       (q, q, q, query.strip().lower()))
    scopes = caller()[2]
    keep = ["username", "name", "title", "department", "desk", "status"]
    if "directory:read" in scopes:
        keep += ["email", "ext"]
    if "directory:contact" in scopes:
        keep += ["mobile"]
    return out([{k: p[k] for k in keep} for p in people] or f"Nobody matches '{query}'.")


# ---- rooms ------------------------------------------------------------------------------------------------
@mcp.tool()
@requires("rooms:read")
def list_rooms() -> str:
    """All meeting rooms with capacity, floor and equipment."""
    return out(data.rows("SELECT name, capacity, floor, equipment FROM rooms ORDER BY floor, name"))


@mcp.tool()
@requires("rooms:read")
def room_availability(room_name: str, day: str | None = None) -> str:
    """Booked slots for a room on a day (default today), between 08:00 and 19:00. Everything else is free."""
    r, d = room(room_name), parse_day(day)
    booked = data.rows("SELECT id, start, end, title, booked_by FROM bookings WHERE room_id = ? AND day = ? ORDER BY start", (r["id"], d))
    return out({"room": r["name"], "day": d, "open_hours": f"{OPEN}-{CLOSE}", "booked": booked})


@mcp.tool()
@requires("rooms:book")
def book_room(room_name: str, start: str, end: str, title: str, day: str | None = None) -> str:
    """Book a room for yourself. Times are 24-hour HH:MM within 08:00-19:00; day is YYYY-MM-DD (default today)."""
    r, d, s, e = room(room_name), parse_day(day), parse_time(start), parse_time(end)
    if d < today():
        raise ToolError("That day is in the past.")
    if not (OPEN <= s < e <= CLOSE):
        raise ToolError(f"Bookings must start before they end and fall within {OPEN}-{CLOSE}.")
    clash = data.rows("SELECT start, end, title FROM bookings WHERE room_id = ? AND day = ? AND start < ? AND end > ?", (r["id"], d, e, s))
    if clash:
        raise ToolError(f"{r['name']} is already booked {clash[0]['start']}-{clash[0]['end']} ('{clash[0]['title']}'). Check room_availability for free slots.")
    bid = data.run("INSERT INTO bookings (room_id, day, start, end, title, booked_by) VALUES (?,?,?,?,?,?)", (r["id"], d, s, e, title, caller()[0]))
    return out({"booking_id": bid, "room": r["name"], "day": d, "start": s, "end": e, "title": title})


@mcp.tool()
@requires("rooms:book")
def my_bookings() -> str:
    """Your upcoming room bookings."""
    return out(data.rows("SELECT b.id, r.name AS room, b.day, b.start, b.end, b.title FROM bookings b JOIN rooms r ON r.id = b.room_id "
                         "WHERE b.booked_by = ? AND b.day >= ? ORDER BY b.day, b.start", (caller()[0], today())))


@mcp.tool()
@requires("rooms:book")
def cancel_booking(booking_id: int) -> str:
    """Cancel a booking. You can cancel your own; the receptionist can cancel any."""
    user, _, scopes = caller()
    b = data.rows("SELECT * FROM bookings WHERE id = ?", (booking_id,))
    if not b:
        raise ToolError(f"No booking {booking_id}.")
    if b[0]["booked_by"] != user and "bookings:manage" not in scopes:
        raise ToolError("You can only cancel your own bookings; ask the front desk.")
    data.run("DELETE FROM bookings WHERE id = ?", (booking_id,))
    return f"Booking {booking_id} cancelled."


# ---- visitors ----------------------------------------------------------------------------------------------------
@mcp.tool()
@requires("visitors:register")
def list_visitors(day: str | None = None, status: Literal["expected", "checked_in", "checked_out"] | None = None) -> str:
    """Visitors for a day (default today). Staff see only their own guests; the receptionist sees everyone."""
    sql, args = "SELECT id, name, company, host_username, day, expected_at, status, badge FROM visitors WHERE day = ?", [parse_day(day)]
    if status:
        sql, args = sql + " AND status = ?", args + [status]
    if "visitors:manage" not in caller()[2]:
        sql, args = sql + " AND host_username = ?", args + [caller()[0]]
    return out(data.rows(sql + " ORDER BY expected_at", args))


@mcp.tool()
@requires("visitors:register")
def register_visitor(name: str, company: str, expected_time: str, day: str | None = None, host: str | None = None) -> str:
    """Announce an expected visitor. Staff register guests for themselves; the receptionist can name another host (username)."""
    user, _, scopes = caller()
    host_user = host if (host and "visitors:manage" in scopes) else user
    if not staff(host_user):
        raise ToolError(f"No staff member '{host_user}' to host the visit.")
    vid = data.run("INSERT INTO visitors (name, company, host_username, day, expected_at) VALUES (?,?,?,?,?)",
                   (name.strip(), company.strip(), host_user, parse_day(day), parse_time(expected_time)))
    return out({"visitor_id": vid, "name": name, "host": host_user, "expected_at": parse_time(expected_time)})


@mcp.tool()
@requires("visitors:self")
def check_in_visitor(name: str) -> str:
    """Check in a visitor who is expected today. Prints a badge and tells the host. Works for the lobby kiosk."""
    match = data.rows("SELECT * FROM visitors WHERE lower(name) = lower(?) AND day = ? AND status = 'expected'", (name.strip(), today()))
    if not match:
        return "I can't find an expected visit under that name today. Please see the front desk."
    v = match[0]
    badge = f"V-{v['id']:03d}"
    data.run("UPDATE visitors SET status = 'checked_in', badge = ?, checked_in_at = ? WHERE id = ?", (badge, datetime.now().strftime("%Y-%m-%d %H:%M"), v["id"]))
    host = staff(v["host_username"])
    notify(v["host_username"], f"Your visitor {v['name']} ({v['company']}) has arrived at reception.")
    where = f"{host['name']} ({host['department']}), desk {host['desk']}" if host else v["host_username"]
    note = "" if host and host["status"] == "in_office" else " Their host is not in the office right now, so the front desk will help."
    return out({"checked_in": v["name"], "badge": badge, "host": where, "message": f"Welcome {v['name']}! Badge {badge}. {where} has been notified.{note}"})


@mcp.tool()
@requires("visitors:manage")
def check_out_visitor(name: str) -> str:
    """Check out a visitor who is currently checked in. Receptionist only."""
    n = data.run("UPDATE visitors SET status = 'checked_out' WHERE lower(name) = lower(?) AND status = 'checked_in'", (name.strip(),))
    return f"{name} checked out." if n else f"No checked-in visitor named '{name}'."


# ---- notifications & packages ----------------------------------------------------------------------------------
@mcp.tool()
@requires("notifications:own")
def my_notifications() -> str:
    """Your unread notifications (visitor arrivals, packages). They are marked read once shown."""
    user = caller()[0]
    items = data.rows("SELECT id, message, created_at FROM notifications WHERE username = ? AND read = 0 ORDER BY id", (user,))
    data.run("UPDATE notifications SET read = 1 WHERE username = ?", (user,))
    return out(items or "No new notifications.")


@mcp.tool()
@requires("packages:own")
def my_packages() -> str:
    """Packages waiting for you at reception."""
    return out(data.rows("SELECT id, carrier, arrived_on FROM packages WHERE recipient_username = ? AND status = 'waiting'", (caller()[0],)) or "No packages waiting for you.")


@mcp.tool()
@requires("packages:manage")
def list_packages(status: Literal["waiting", "collected"] = "waiting") -> str:
    """All packages with a status. Receptionist only."""
    return out(data.rows("SELECT id, recipient_username, carrier, arrived_on, status FROM packages WHERE status = ? ORDER BY id", (status,)))


@mcp.tool()
@requires("packages:manage")
def log_package(recipient: str, carrier: str) -> str:
    """Log a delivered package and notify the recipient (username). Receptionist only."""
    if not staff(recipient):
        raise ToolError(f"No staff member '{recipient}'.")
    pid = data.run("INSERT INTO packages (recipient_username, carrier, arrived_on) VALUES (?,?,?)", (recipient, carrier, today()))
    notify(recipient, f"A {carrier} package has arrived for you at reception.")
    return f"Package {pid} logged for {recipient}; they have been notified."


@mcp.tool()
@requires("packages:manage")
def mark_package_collected(package_id: int) -> str:
    """Mark a package as handed over. Receptionist only."""
    return f"Package {package_id} collected." if data.run("UPDATE packages SET status = 'collected' WHERE id = ?", (package_id,)) else f"No package {package_id}."


# ---- tickets --------------------------------------------------------------------------------------------------------------
@mcp.tool()
@requires("tickets:report")
def report_issue(category: Literal["it", "facilities", "cleaning", "security"], description: str) -> str:
    """Report a problem (broken equipment, temperature, spill, security concern). Creates a ticket."""
    tid = data.run("INSERT INTO tickets (category, description, reported_by, created_on) VALUES (?,?,?,?)", (category, description, caller()[0], today()))
    return f"Ticket #{tid} opened ({category})."


@mcp.tool()
@requires("tickets:report")
def list_tickets(status: Literal["open", "in_progress", "resolved"] | None = None) -> str:
    """Tickets. Staff see their own; the receptionist sees all."""
    sql, args = "SELECT id, category, description, reported_by, status, created_on FROM tickets WHERE 1=1", []
    if status:
        sql, args = sql + " AND status = ?", args + [status]
    if "tickets:manage" not in caller()[2]:
        sql, args = sql + " AND reported_by = ?", args + [caller()[0]]
    return out(data.rows(sql + " ORDER BY id", args))


@mcp.tool()
@requires("tickets:manage")
def update_ticket(ticket_id: int, status: Literal["open", "in_progress", "resolved"]) -> str:
    """Change a ticket's status. Receptionist only."""
    return f"Ticket #{ticket_id} is now {status}." if data.run("UPDATE tickets SET status = ? WHERE id = ?", (status, ticket_id)) else f"No ticket {ticket_id}."


@mcp.tool()
@requires("audit:read")
def view_audit_log(limit: int = 20) -> str:
    """Recent tool calls (who, role, tool, outcome). Receptionist only."""
    return out(audit.recent(limit))


# ---- running it ------------------------------------------------------------------------------------------------------------
def is_up(url: str) -> bool:
    try:
        return httpx.post(url, json={}, timeout=2).status_code in (200, 400, 401, 405, 406)  # any HTTP answer = server is there
    except httpx.HTTPError:
        return False


def start_in_thread(host: str = HOST, port: int = PORT) -> uvicorn.Server:
    """Run the server inside another process (the Streamlit app uses this so one command is enough)."""
    server = uvicorn.Server(uvicorn.Config(mcp.streamable_http_app(host=host), host=host, port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    return server


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=HOST)
    ap.add_argument("--port", type=int, default=PORT)
    a = ap.parse_args()
    print(f"office-desk MCP server on http://{a.host}:{a.port}/mcp (bearer token required)", file=sys.stderr)
    uvicorn.run(mcp.streamable_http_app(host=a.host), host=a.host, port=a.port, log_level="info")


if __name__ == "__main__":
    main()
