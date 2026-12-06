"""An append-only record of every tool call: who, which role, what, and whether it was allowed.

It lives in its own SQLite file, so the SQL tool (which only opens sales.db) can never read or change it.
"""
import json
import sqlite3

from common.db import data_dir


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(data_dir() / "audit.db")
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE IF NOT EXISTS audit_log (id INTEGER PRIMARY KEY, ts TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,"
        " user TEXT NOT NULL, role TEXT NOT NULL, tool TEXT NOT NULL, args TEXT NOT NULL, outcome TEXT NOT NULL)"
    )
    return conn


def record(user: str, role: str, tool: str, args: dict, outcome: str) -> None:
    conn = _conn()
    try:
        conn.execute("INSERT INTO audit_log (user, role, tool, args, outcome) VALUES (?,?,?,?,?)",
                     (user, role, tool, json.dumps(args, default=str)[:500], outcome))
        conn.commit()
    finally:
        conn.close()


def recent(limit: int = 20) -> list[dict]:
    conn = _conn()
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (max(1, min(limit, 100)),))]
    finally:
        conn.close()
