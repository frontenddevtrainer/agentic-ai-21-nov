"""A tiny web front end:  GET / (form), POST /story (topic -> new story, then its reading screen), GET /healthz,
GET /library (bookshelf), GET /read/<id>?page=N (one page at a time), POST /read/<id>/feedback (face + comment).

One story takes 30-90 seconds, so requests are limited (STORY_MAX_JOBS at a time) and answered with 429 when busy.
There is NO login: publish the port only to people you trust, because every story spends OpenRouter credits.
"""
import html
import json
import os
import re
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from story_agent import db, reader, runner

MAX_BODY = 8_192
OUT_DIR = Path(os.environ.get("STORY_OUT_DIR", "/out"))
SLOTS = threading.BoundedSemaphore(int(os.environ.get("STORY_MAX_JOBS", "2")))

FORM = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Story maker</title><style>body{font-family:"Comic Sans MS","Trebuchet MS",system-ui,sans-serif;background:#fffaf0;color:#2b2d42;max-width:34rem;margin:3rem auto;padding:0 1rem;font-size:1.15rem}
input,select,button{font:inherit;padding:.6rem;border-radius:.6rem;border:2px solid #f0d9a8;width:100%;margin:.3rem 0 1rem}button{background:#ffd166;cursor:pointer;font-weight:bold}</style></head><body>
<h1>&#128214; Story maker</h1><p>Tell me a topic and I will write a little story with character designs.</p>
<form method="post" action="/story"><label>Topic<input name="topic" maxlength="200" placeholder="a shy dragon who loves baking"></label>
<label>Improve an earlier story (optional)<input name="previous" maxlength="100" list="stories" autocomplete="off" placeholder="its name on the bookshelf"></label><datalist id="stories"><!--titles--></datalist>
<p><small>Its readers' comments are used to write a better version. You can then leave the topic empty.</small></p>
<label>Reader's age<select name="age"><option>3</option><option>4</option><option selected>5</option><option>6</option><option>7</option><option>8</option><option>10</option></select></label>
<label>Pages<select name="pages"><option>4</option><option selected>6</option><option>8</option></select></label>
<button>Write my story</button></form><p><a href="/library">&#128218; Read the stories on the bookshelf</a></p><p><small>It can take up to two minutes. Please wait on this page.</small></p></body></html>"""


def form_page() -> bytes:
    """The form, with the bookshelf's story names as suggestions."""
    try:
        titles = dict.fromkeys(s["title"] for s in db.list_stories(db.path_for(OUT_DIR)))
    except (sqlite3.Error, OSError):
        titles = {}  # the form still works without suggestions
    options = "".join(f'<option value="{html.escape(t)}"></option>' for t in titles)
    return FORM.replace("<!--titles-->", options).encode()


def error_page(title: str, message: str) -> bytes:
    return (f'<!doctype html><meta charset="utf-8"><body style="font-family:system-ui;max-width:34rem;margin:3rem auto"><h1>{html.escape(title)}</h1>'
            f'<p>{html.escape(message)}</p><p><a href="/">Try again</a></p>').encode()


class Handler(BaseHTTPRequestHandler):
    server_version = "StoryAgent"

    def send(self, code: int, body: bytes, ctype: str = "text/html; charset=utf-8", extra: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def send_reader(self, code: int, body: str) -> None:
        self.send(code, body.encode(), extra={"Content-Security-Policy": reader.CSP})

    def redirect(self, location: str) -> None:
        self.send(303, b"", extra={"Location": location})

    def not_found(self) -> None:
        self.send(404, error_page("Not found", "There is nothing here."))

    def bookshelf_trouble(self, error: Exception) -> None:
        self.log_message("database error: %s", error)
        self.send(500, error_page("The bookshelf is stuck", "Please ask a grown-up for help."))

    def show_story(self, story_id: int, number: int, code: int = 200, **kwargs) -> None:
        path = db.path_for(OUT_DIR)
        story = db.get_story(path, story_id)
        if story is None:
            return self.not_found()
        self.send_reader(code, reader.read(story_id, story, number, db.list_feedback(path, story_id), **kwargs))

    def do_GET(self) -> None:  # noqa: N802
        url = urlsplit(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        match = re.fullmatch(r"/read/(\d{1,12})", url.path)
        try:
            if url.path == "/library":
                return self.send_reader(200, reader.library(db.list_stories(db.path_for(OUT_DIR))))
            if match:
                number = query.get("page", "0")
                number = int(number) if re.fullmatch(r"\d{1,3}", number) else 0
                thanks = "Thank you for telling us what you think!" if "thanks" in query else ""
                return self.show_story(int(match[1]), number, message=thanks)
        except (sqlite3.Error, OSError) as e:
            return self.bookshelf_trouble(e)
        if self.path == "/healthz":
            self.send(200, b"ok", "text/plain")
        elif self.path in ("/", "/index.html"):
            self.send(200, form_page(), extra={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'"})
        else:
            self.not_found()

    def do_POST(self) -> None:  # noqa: N802
        match = re.fullmatch(r"/read/(\d{1,12})/feedback", self.path)
        if self.path != "/story" and not match:
            return self.not_found()
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            return self.send(413, error_page("Too big", "That request is too large."))
        raw = self.rfile.read(length).decode(errors="replace")
        if "json" in (self.headers.get("Content-Type") or ""):
            try:
                form = json.loads(raw)
            except json.JSONDecodeError:
                return self.send(400, error_page("Bad request", "The request is not valid JSON."))
        else:
            form = {k: v[0] for k, v in parse_qs(raw).items()}
        if match:
            return self.post_feedback(int(match[1]), form if isinstance(form, dict) else {})
        if not isinstance(form, dict):
            return self.send(400, error_page("Please check the form", "The request is not a form."))
        name, previous, db_path = str(form.get("previous") or "").strip(), None, db.path_for(OUT_DIR)
        if name:
            try:
                previous = db.find_story(db_path, name)
            except (sqlite3.Error, OSError) as e:
                return self.bookshelf_trouble(e)
            if previous is None:
                return self.send(400, error_page("Story not found", f"There is no story called '{name[:100]}' on the bookshelf."))
        try:
            topic = str(form.get("topic") or "")
            if previous and not topic.strip():
                topic = previous["topic"] or previous["title"]
            topic = runner.clean_topic(topic)
            age, pages = int(form.get("age", 5)), int(form.get("pages", 6))
        except (ValueError, TypeError) as e:
            return self.send(400, error_page("Please check the form", str(e) if isinstance(e, ValueError) else "Age and pages must be numbers."))
        if not SLOTS.acquire(blocking=False):
            return self.send(429, error_page("The storytellers are busy", "Please try again in a minute."), extra={"Retry-After": "30"})
        try:
            result = runner.generate(topic, age, pages, previous_id=previous["id"] if previous else None, db_path=db_path)
            try:
                runner.save(result, OUT_DIR)
            except OSError:
                pass  # saving a copy is a bonus; the reader still gets the story
            try:
                story_id = db.add_story(db.path_for(OUT_DIR), result.story, result.json_text, topic)
            except (sqlite3.Error, OSError) as e:
                self.log_message("could not store the story: %s", e)
                self.send(200, result.html.encode())  # the story cost money: show it anyway
            else:
                self.redirect(f"/read/{story_id}")
        except runner.GenerationError as e:
            self.send(502, error_page("The storyteller had trouble", str(e)))
        finally:
            SLOTS.release()

    def post_feedback(self, story_id: int, form: dict) -> None:
        path = db.path_for(OUT_DIR)
        try:
            story = db.get_story(path, story_id)
            if story is None:
                return self.not_found()
            end = len(story.pages) + 1
            try:
                rating, nickname, comment = reader.clean_feedback(form)
            except ValueError as e:
                return self.show_story(story_id, end, 400, message=str(e), values=form)
            if not db.add_feedback(path, story_id, rating, nickname, comment):
                return self.show_story(story_id, end, 429, message="This story has lots of comments already. Thank you!")
            self.redirect(f"/read/{story_id}?page={end}&thanks=1")
        except (sqlite3.Error, OSError) as e:
            self.bookshelf_trouble(e)

    def log_message(self, fmt: str, *args) -> None:
        print(f"{self.address_string()} {fmt % args}", flush=True)


def serve(host: str = "0.0.0.0", port: int = 8080) -> None:
    try:
        db.import_folder(db.path_for(OUT_DIR), OUT_DIR)  # stories written before there was a database
    except (sqlite3.Error, OSError) as e:
        print(f"warning: the story database is not available: {e}", flush=True)
    print(f"Story maker on http://{host}:{port}  (stories are also saved to {OUT_DIR})", flush=True)
    ThreadingHTTPServer((host, port), Handler).serve_forever()
