"""The shared SQLite sales database and the safe way to query it.

data/sales.db  - customers (with PII), products, orders, order_items   (what the MCP server exposes)
data/audit.db  - who called which tool (demo 2); kept in its own file so it can never be reached by run_query
"""
import os
import random
import re
import sqlite3
import time
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_ROWS = 50
TIMEOUT_S = 5.0


def data_dir() -> Path:
    d = Path(os.environ.get("MCP_DATA_DIR", ROOT / "data"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def sales_path() -> Path:
    return data_dir() / "sales.db"


SCHEMA = """
CREATE TABLE customers (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL, phone TEXT NOT NULL,
  country TEXT NOT NULL, segment TEXT NOT NULL CHECK (segment IN ('consumer','smb','enterprise')),
  created_at TEXT NOT NULL
);
CREATE TABLE products (id INTEGER PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL, price REAL NOT NULL);
CREATE TABLE orders (
  id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id),
  ordered_at TEXT NOT NULL, status TEXT NOT NULL CHECK (status IN ('paid','refunded','cancelled'))
);
CREATE TABLE order_items (
  order_id INTEGER NOT NULL REFERENCES orders(id), product_id INTEGER NOT NULL REFERENCES products(id),
  qty INTEGER NOT NULL, unit_price REAL NOT NULL, PRIMARY KEY (order_id, product_id)
);
"""

FIRST = ["Ava", "Ben", "Chloe", "Dev", "Elena", "Farid", "Grace", "Hiro", "Isla", "Jon", "Kira", "Liam", "Maya", "Noah", "Omar"]
LAST = ["Rao", "Carter", "Dubois", "Patel", "Novak", "Haddad", "Kim", "Tanaka", "Reyes", "Silva", "Okafor", "Berg"]
PRODUCTS = [("Agent Starter Kit", "software", 49), ("Vector DB Pro (annual)", "software", 299), ("Prompt Library", "software", 19),
            ("GPU Credits 100h", "compute", 150), ("GPU Credits 1000h", "compute", 1300), ("Workshop Seat", "training", 500),
            ("Team Training Day", "training", 4000), ("Support Plan", "services", 900)]


def build_sales() -> None:
    """(Re)create sales.db with deterministic data (fixed random seed)."""
    path = sales_path()
    path.unlink(missing_ok=True)
    rnd = random.Random(7)
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    for i in range(1, 61):
        first, last = rnd.choice(FIRST), rnd.choice(LAST)
        db.execute("INSERT INTO customers VALUES (?,?,?,?,?,?,?)",
                   (i, f"{first} {last}", f"{first}.{last}{i}@example.com".lower(), f"+1-555-01{i:02d}",
                    rnd.choice(["US", "UK", "DE", "IN", "AU", "CA"]), rnd.choice(["consumer", "consumer", "smb", "smb", "enterprise"]),
                    (date(2025, 1, 1) + timedelta(days=rnd.randrange(300))).isoformat()))
    db.executemany("INSERT INTO products (name, category, price) VALUES (?,?,?)", PRODUCTS)
    for oid in range(1, 401):
        db.execute("INSERT INTO orders VALUES (?,?,?,?)", (oid, rnd.randint(1, 60),
                   (date(2025, 6, 1) + timedelta(days=rnd.randrange(180))).isoformat(),
                   rnd.choice(["paid"] * 7 + ["refunded", "cancelled"])))
        for pid in rnd.sample(range(1, 9), 1 + oid % 3):
            db.execute("INSERT INTO order_items VALUES (?,?,?,?)", (oid, pid, rnd.randint(1, 3), PRODUCTS[pid - 1][2]))
    db.commit()
    db.close()


def ensure_sales() -> Path:
    if not sales_path().exists():
        build_sales()
    return sales_path()


# ---- querying -------------------------------------------------------------------------------------------
_FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|create|replace|attach|detach|pragma|vacuum|reindex)\b", re.I)


def guard(sql: str) -> str | None:
    """Layer 1: only a single SELECT/WITH statement."""
    s = sql.strip().rstrip(";")
    if ";" in s:
        return "Only one statement is allowed."
    if not re.match(r"^(select|with)\b", s, re.I):
        return "Only SELECT queries are allowed."
    if _FORBIDDEN.search(s):
        return "Query contains a forbidden keyword; only read-only SELECTs are allowed."
    return None


def _allow_only_reads(hidden_columns: frozenset[tuple[str, str]]):
    allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}

    def authorizer(action, arg1, arg2, dbname, source):
        if action not in allowed:
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_READ and (arg1, arg2) in hidden_columns:
            return sqlite3.SQLITE_IGNORE  # the column reads as NULL, the query still works
        return sqlite3.SQLITE_OK

    return authorizer


def table_columns(table: str) -> list[dict]:
    """Schema introspection with our own fixed query (the model never supplies SQL here), so it runs on a
    plain read-only connection: the authorizer used for model-written SQL would reject pragma_table_info."""
    conn = sqlite3.connect(f"{ensure_sales().resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT name AS column_name, type AS data_type FROM pragma_table_info(?)", (table,))]
    finally:
        conn.close()


def readonly_connection(hidden_columns: frozenset[tuple[str, str]] = frozenset()) -> sqlite3.Connection:
    """Layers 2-4: file opened read-only, query_only pragma, an authorizer (and column masking), a timeout."""
    conn = sqlite3.connect(f"{ensure_sales().resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    conn.set_authorizer(_allow_only_reads(hidden_columns))
    deadline = time.monotonic() + TIMEOUT_S
    conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
    return conn


def select(sql: str, params=(), hidden_columns: frozenset[tuple[str, str]] = frozenset(), limit: int = MAX_ROWS) -> list[dict]:
    conn = readonly_connection(hidden_columns)
    try:
        return [dict(r) for r in conn.execute(f"SELECT * FROM ({sql.strip().rstrip(';')}) LIMIT {int(limit)}", params).fetchall()]
    finally:
        conn.close()


def write_connection() -> sqlite3.Connection:
    """Only used by the one admin-only write tool in demo 2."""
    conn = sqlite3.connect(ensure_sales())
    conn.row_factory = sqlite3.Row
    return conn
