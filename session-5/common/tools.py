"""The business logic both demos share. Plain functions - no MCP, no auth - so it is easy to test and reuse."""
import json

from common import db

GROUPS = {  # what sales_summary can group by (an allow-list: the model never writes this SQL)
    "country": "c.country",
    "segment": "c.segment",
    "category": "p.category",
    "month": "substr(o.ordered_at, 1, 7)",
}

REVENUE_FROM = (
    "FROM order_items i JOIN orders o ON o.id = i.order_id JOIN customers c ON c.id = o.customer_id "
    "JOIN products p ON p.id = i.product_id WHERE o.status = 'paid'"
)


def list_tables() -> list[dict]:
    names = [r["name"] for r in db.select("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    return [{"table": n, "rows": db.select(f'SELECT count(*) AS n FROM "{n}"')[0]["n"]} for n in names]


def describe_table(table: str) -> dict | str:
    if not db.select("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)):
        return f"No table named '{table}'. Call list_tables to see what exists."
    return {"columns": db.table_columns(table)}


def sales_summary(group_by: str = "country", top: int = 10) -> list[dict] | str:
    if group_by not in GROUPS:
        return f"group_by must be one of {sorted(GROUPS)}"
    g = GROUPS[group_by]
    return db.select(
        f"SELECT {g} AS {group_by}, round(sum(i.qty * i.unit_price), 2) AS revenue, count(DISTINCT o.id) AS orders "
        f"{REVENUE_FROM} GROUP BY 1 ORDER BY revenue DESC",
        limit=max(1, min(int(top), 50)),
    )


def get_order(order_id: int) -> dict | str:
    rows = db.select("SELECT id, customer_id, ordered_at, status FROM orders WHERE id = ?", (order_id,))
    if not rows:
        return f"No order {order_id}."
    items = db.select(
        "SELECT p.name AS product, i.qty, i.unit_price FROM order_items i JOIN products p ON p.id = i.product_id WHERE i.order_id = ?",
        (order_id,),
    )
    return {**rows[0], "items": items, "total": round(sum(x["qty"] * x["unit_price"] for x in items), 2)}


def run_query(sql: str, hidden_columns: frozenset[tuple[str, str]] = frozenset()) -> list[dict] | str:
    problem = db.guard(sql)
    if problem:
        return f"REJECTED: {problem}"
    try:
        return db.select(sql, hidden_columns=hidden_columns)
    except Exception as e:  # fed back to the model so it can fix its own SQL
        return f"SQL ERROR: {e}"


def as_text(obj) -> str:
    return obj if isinstance(obj, str) else json.dumps(obj, default=str)
