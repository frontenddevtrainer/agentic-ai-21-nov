"""SQLite storage for stories and the readers' feedback (standard library only).

The file is STORY_DB, or stories.db in the output folder. Every call opens its own connection, so it is safe to use
from the web server's threads. A story is stored as the model's JSON and validated again when it is read back.
"""
import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from story_agent import schema

MAX_FEEDBACK_PER_STORY = 200

SCHEMA = """
CREATE TABLE IF NOT EXISTS stories (
    id          INTEGER PRIMARY KEY,
    title       TEXT NOT NULL,
    tagline     TEXT NOT NULL,
    topic       TEXT NOT NULL,
    story_json  TEXT NOT NULL,
    digest      TEXT NOT NULL UNIQUE,
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS feedback (
    id          INTEGER PRIMARY KEY,
    story_id    INTEGER NOT NULL REFERENCES stories(id) ON DELETE CASCADE,
    rating      INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 4),
    nickname    TEXT NOT NULL DEFAULT '',
    comment     TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS feedback_story ON feedback(story_id);
"""


def path_for(out_dir: Path) -> Path:
    return Path(os.environ.get("STORY_DB") or Path(out_dir) / "stories.db")


@contextmanager
def connect(path: Path):
    """One transaction on a fresh connection: committed on success, rolled back on error, always closed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path), timeout=10)
    try:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        con.executescript(SCHEMA)
        with con:
            yield con
    finally:
        con.close()


def add_story(path: Path, story: schema.Story, json_text: str, topic: str = "") -> int:
    """Store a story and return its id. The same JSON is only stored once."""
    digest = hashlib.sha256(json_text.encode()).hexdigest()
    with connect(path) as con:
        con.execute("INSERT OR IGNORE INTO stories (title, tagline, topic, story_json, digest) VALUES (?, ?, ?, ?, ?)",
                    (story.title, story.tagline, topic, json_text, digest))
        return con.execute("SELECT id FROM stories WHERE digest = ?", (digest,)).fetchone()["id"]


def _parse(json_text: str) -> schema.Story:
    return schema.parse(json.loads(json_text), min_pages=1, max_pages=12)


def import_folder(path: Path, folder: Path) -> int:
    """Add the story .json files already in `folder` (written before there was a database). Bad files are skipped."""
    count = 0
    for file in sorted(Path(folder).glob("*.json"), key=lambda f: f.stat().st_mtime):
        try:
            text = file.read_text(errors="replace")
            add_story(path, _parse(text), text)
            count += 1
        except (OSError, ValueError):  # unreadable, not JSON, or not a story
            continue
    return count


def get_json(path: Path, story_id: int) -> str | None:
    with connect(path) as con:
        row = con.execute("SELECT story_json FROM stories WHERE id = ?", (story_id,)).fetchone()
    return row["story_json"] if row else None


def get_story(path: Path, story_id: int) -> schema.Story | None:
    text = get_json(path, story_id)
    return _parse(text) if text else None


def find_story(path: Path, name: str) -> sqlite3.Row | None:
    """The story with this title, ignoring case and extra spaces. If several share it, the newest one."""
    wanted = " ".join(name.split()).casefold()
    with connect(path) as con:
        for row in con.execute("SELECT id, title, topic FROM stories ORDER BY id DESC"):
            if " ".join(row["title"].split()).casefold() == wanted:
                return row
    return None


def rating_counts(path: Path, story_id: int) -> dict[int, int]:
    with connect(path) as con:
        rows = con.execute("SELECT rating, COUNT(*) AS n FROM feedback WHERE story_id = ? GROUP BY rating", (story_id,))
        return {r["rating"]: r["n"] for r in rows}


def list_stories(path: Path, limit: int = 100) -> list[sqlite3.Row]:
    """Newest first, each with how many readers answered and their average rating."""
    with connect(path) as con:
        return con.execute(
            "SELECT s.id, s.title, s.tagline, COUNT(f.id) AS votes, AVG(f.rating) AS rating "
            "FROM stories s LEFT JOIN feedback f ON f.story_id = s.id "
            "GROUP BY s.id ORDER BY s.id DESC LIMIT ?", (limit,)).fetchall()


def add_feedback(path: Path, story_id: int, rating: int, nickname: str, comment: str) -> bool:
    """False if this story already has as much feedback as it may hold."""
    with connect(path) as con:
        cur = con.execute(
            "INSERT INTO feedback (story_id, rating, nickname, comment) SELECT ?, ?, ?, ? "
            "WHERE (SELECT COUNT(*) FROM feedback WHERE story_id = ?) < ?",
            (story_id, rating, nickname, comment, story_id, MAX_FEEDBACK_PER_STORY))
        return cur.rowcount == 1


def list_feedback(path: Path, story_id: int, limit: int = 30) -> list[sqlite3.Row]:
    with connect(path) as con:
        return con.execute("SELECT rating, nickname, comment, created_at FROM feedback WHERE story_id = ? "
                           "ORDER BY id DESC LIMIT ?", (story_id, limit)).fetchall()
