"""A tiny web front end:  GET / (form), POST /story (topic -> story HTML), GET /healthz.

One story takes 30-90 seconds, so requests are limited (STORY_MAX_JOBS at a time) and answered with 429 when busy.
There is NO login: publish the port only to people you trust, because every story spends OpenRouter credits.
"""
import html
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

from story_agent import runner

MAX_BODY = 8_192
OUT_DIR = Path(os.environ.get("STORY_OUT_DIR", "/out"))
SLOTS = threading.BoundedSemaphore(int(os.environ.get("STORY_MAX_JOBS", "2")))

FORM = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Story maker</title><style>body{font-family:"Comic Sans MS","Trebuchet MS",system-ui,sans-serif;background:#fffaf0;color:#2b2d42;max-width:34rem;margin:3rem auto;padding:0 1rem;font-size:1.15rem}
input,select,button{font:inherit;padding:.6rem;border-radius:.6rem;border:2px solid #f0d9a8;width:100%;margin:.3rem 0 1rem}button{background:#ffd166;cursor:pointer;font-weight:bold}</style></head><body>
<h1>&#128214; Story maker</h1><p>Tell me a topic and I will write a little story with character designs.</p>
<form method="post" action="/story"><label>Topic<input name="topic" maxlength="200" required placeholder="a shy dragon who loves baking"></label>
<label>Reader's age<select name="age"><option>3</option><option>4</option><option selected>5</option><option>6</option><option>7</option><option>8</option><option>10</option></select></label>
<label>Pages<select name="pages"><option>4</option><option selected>6</option><option>8</option></select></label>
<button>Write my story</button></form><p><small>It can take up to two minutes. Please wait on this page.</small></p></body></html>"""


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

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/healthz":
            self.send(200, b"ok", "text/plain")
        elif self.path in ("/", "/index.html"):
            self.send(200, FORM.encode(), extra={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'"})
        else:
            self.send(404, error_page("Not found", "There is nothing here."))

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/story":
            return self.send(404, error_page("Not found", "There is nothing here."))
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
        try:
            topic = runner.clean_topic(str(form.get("topic", "")))
            age, pages = int(form.get("age", 5)), int(form.get("pages", 6))
        except (ValueError, TypeError) as e:
            return self.send(400, error_page("Please check the form", str(e) if isinstance(e, ValueError) else "Age and pages must be numbers."))
        if not SLOTS.acquire(blocking=False):
            return self.send(429, error_page("The storytellers are busy", "Please try again in a minute."), extra={"Retry-After": "30"})
        try:
            result = runner.generate(topic, age, pages)
            try:
                runner.save(result, OUT_DIR)
            except OSError:
                pass  # saving a copy is a bonus; the reader still gets the story
            self.send(200, result.html.encode())
        except runner.GenerationError as e:
            self.send(502, error_page("The storyteller had trouble", str(e)))
        finally:
            SLOTS.release()

    def log_message(self, fmt: str, *args) -> None:
        print(f"{self.address_string()} {fmt % args}", flush=True)


def serve(host: str = "0.0.0.0", port: int = 8080) -> None:
    print(f"Story maker on http://{host}:{port}  (stories are also saved to {OUT_DIR})", flush=True)
    ThreadingHTTPServer((host, port), Handler).serve_forever()
