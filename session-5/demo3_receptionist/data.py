"""The office database (office.db): staff, rooms, bookings, visitors, packages, tickets, notifications."""
import sqlite3
from datetime import date, timedelta

from common.db import data_dir

SCHEMA = """
CREATE TABLE staff (id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, name TEXT NOT NULL, title TEXT NOT NULL,
  department TEXT NOT NULL, desk TEXT NOT NULL, email TEXT NOT NULL, ext TEXT NOT NULL, mobile TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('in_office','remote','out')));
CREATE TABLE rooms (id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, capacity INTEGER NOT NULL, floor INTEGER NOT NULL, equipment TEXT NOT NULL);
CREATE TABLE bookings (id INTEGER PRIMARY KEY, room_id INTEGER NOT NULL REFERENCES rooms(id), day TEXT NOT NULL,
  start TEXT NOT NULL, end TEXT NOT NULL, title TEXT NOT NULL, booked_by TEXT NOT NULL);
CREATE TABLE visitors (id INTEGER PRIMARY KEY, name TEXT NOT NULL, company TEXT NOT NULL, host_username TEXT NOT NULL,
  day TEXT NOT NULL, expected_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'expected'
  CHECK (status IN ('expected','checked_in','checked_out')), badge TEXT, checked_in_at TEXT);
CREATE TABLE packages (id INTEGER PRIMARY KEY, recipient_username TEXT NOT NULL, carrier TEXT NOT NULL,
  arrived_on TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting','collected')));
CREATE TABLE tickets (id INTEGER PRIMARY KEY, category TEXT NOT NULL CHECK (category IN ('it','facilities','cleaning','security')),
  description TEXT NOT NULL, reported_by TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open'
  CHECK (status IN ('open','in_progress','resolved')), created_on TEXT NOT NULL);
CREATE TABLE notifications (id INTEGER PRIMARY KEY, username TEXT NOT NULL, message TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, read INTEGER NOT NULL DEFAULT 0);
"""

STAFF = [  # username, name, title, department, desk, ext, status
    ("dana", "Dana Whitfield", "Product Manager", "Product", "3-14", "4102", "in_office"),
    ("riley", "Riley Chen", "Office Coordinator", "Front Desk", "1-01", "4100", "in_office"),
    ("sam", "Sam Okafor", "Senior Engineer", "Engineering", "3-22", "4215", "in_office"),
    ("priya", "Priya Nair", "Finance Lead", "Finance", "2-07", "4310", "remote"),
    ("marcus", "Marcus Bell", "Account Executive", "Sales", "2-15", "4420", "in_office"),
    ("elena", "Elena Rossi", "HR Partner", "People", "2-02", "4150", "in_office"),
    ("tom", "Tom Becker", "Facilities Manager", "Facilities", "G-03", "4180", "out"),
    ("aisha", "Aisha Khan", "Chief Executive", "Executive", "4-01", "4001", "in_office"),
]
ROOMS = [("Aurora", 12, 3, "projector, whiteboard, video call"), ("Boreal", 6, 3, "TV screen, whiteboard"),
         ("Cascade", 4, 2, "huddle room, TV screen"), ("Delta", 20, 4, "boardroom, projector, video call"),
         ("Ember", 2, 2, "phone booth")]


def path():
    return data_dir() / "office.db"


def build_office() -> None:
    p = path()
    p.unlink(missing_ok=True)
    today = date.today().isoformat()
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    db = sqlite3.connect(p)
    db.executescript(SCHEMA)
    for u, name, title, dept, desk, ext, status in STAFF:
        n = len(db.execute("SELECT 1 FROM staff").fetchall()) + 1
        db.execute("INSERT INTO staff (username, name, title, department, desk, email, ext, mobile, status) VALUES (?,?,?,?,?,?,?,?,?)",
                   (u, name, title, dept, desk, f"{u}@helio.example", ext, f"+1-555-02{n:02d}", status))
    db.executemany("INSERT INTO rooms (name, capacity, floor, equipment) VALUES (?,?,?,?)", ROOMS)
    db.executemany("INSERT INTO bookings (room_id, day, start, end, title, booked_by) VALUES (?,?,?,?,?,?)", [
        (1, today, "09:00", "10:30", "Sprint planning", "sam"), (1, today, "14:00", "15:00", "Customer demo", "marcus"),
        (4, today, "11:00", "12:00", "Board prep", "aisha"), (2, today, "10:00", "11:00", "1:1 catch-up", "dana"),
        (1, tomorrow, "10:00", "11:00", "Roadmap review", "dana")])
    db.executemany("INSERT INTO visitors (name, company, host_username, day, expected_at, status, badge, checked_in_at) VALUES (?,?,?,?,?,?,?,?)", [
        ("Jordan Lee", "Acme Corp", "sam", today, "10:30", "expected", None, None),
        ("Mei Tanaka", "Globex", "dana", today, "13:00", "expected", None, None),
        ("Carlos Vega", "Initech", "priya", today, "15:30", "expected", None, None),
        ("Fatima Noor", "Umbrella Ltd", "marcus", today, "09:00", "checked_in", "V-001", f"{today} 09:04")])
    db.executemany("INSERT INTO packages (recipient_username, carrier, arrived_on) VALUES (?,?,?)",
                   [("dana", "FedEx", today), ("sam", "UPS", today), ("dana", "Amazon", tomorrow)])
    db.executemany("INSERT INTO tickets (category, description, reported_by, status, created_on) VALUES (?,?,?,?,?)", [
        ("it", "Monitor flickers at desk 3-22", "sam", "open", today), ("facilities", "Boreal room air conditioning too cold", "dana", "in_progress", today)])
    db.commit()
    db.close()


def ensure_office():
    if not path().exists():
        build_office()
    return path()


def rows(sql: str, params=()) -> list[dict]:
    conn = sqlite3.connect(ensure_office())
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def run(sql: str, params=()) -> int:
    """Execute one write; returns the last inserted row id (or rowcount for UPDATE/DELETE)."""
    conn = sqlite3.connect(ensure_office())
    try:
        cur = conn.execute(sql, params)
        conn.commit()
        return cur.lastrowid if sql.lstrip().upper().startswith("INSERT") else cur.rowcount
    finally:
        conn.close()
