"""  python -m story_agent "a shy dragon who loves baking" [--age 5] [--pages 6] [--out /out]
     python -m story_agent --previous "Pip the Baker Dragon"      (improve it using readers' feedback)
     python -m story_agent serve [--port 8080]
"""
import argparse
import os
import sqlite3
import sys
from pathlib import Path

from story_agent import db, runner, server


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    # In a container run with `--user $(id -u):$(id -g)` there may be no home directory; opencode needs a writable one.
    home = Path(os.environ.get("HOME", "/tmp/home"))
    try:
        home.mkdir(parents=True, exist_ok=True)
    except OSError:
        os.environ["HOME"] = "/tmp/home"
        Path("/tmp/home").mkdir(parents=True, exist_ok=True)
    if argv and argv[0] == "serve":
        ap = argparse.ArgumentParser(prog="story_agent serve")
        ap.add_argument("--host", default="0.0.0.0")
        ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8080")))
        a = ap.parse_args(argv[1:])
        server.serve(a.host, a.port)
        return 0
    ap = argparse.ArgumentParser(prog="story_agent", description="Write a kids' story with character designs, as one HTML file.")
    ap.add_argument("topic", nargs="*", help="what the story is about")
    ap.add_argument("--previous", help="name of an earlier story to improve using its feedback")
    ap.add_argument("--age", type=int, default=5)
    ap.add_argument("--pages", type=int, default=6)
    ap.add_argument("--out", default=os.environ.get("STORY_OUT_DIR", "/out"))
    a = ap.parse_args(argv)
    topic, previous, db_path = " ".join(a.topic), None, db.path_for(Path(a.out))
    try:
        if a.previous:
            previous = db.find_story(db_path, a.previous)
            if previous is None:
                raise ValueError(f"there is no story called '{a.previous}' on the bookshelf")
            topic = topic or previous["topic"] or previous["title"]
        topic = runner.clean_topic(topic)
        result = runner.generate(topic, a.age, a.pages, previous_id=previous["id"] if previous else None, db_path=db_path)
    except (ValueError, OSError, sqlite3.Error, runner.GenerationError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    path = runner.save(result, Path(a.out))
    try:
        db.add_story(db_path, result.story, result.json_text, topic)
    except (sqlite3.Error, OSError) as e:
        print(f"warning: the story was not added to the bookshelf: {e}", file=sys.stderr)
    print(f"Wrote {path}  ({len(result.story.characters)} characters, {len(result.story.pages)} pages, {result.attempts} attempt(s))")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
