import json
import os
import shutil
import stat
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from story_agent import __main__ as cli
from story_agent import runner, server
from tests.conftest import GOOD
from tests.mock_openai import MockOpenAI, has_tool_result, tool_names


# ---- a fake `opencode` executable: behaviour is chosen per call from a JSON plan -------------------------------
@pytest.fixture
def fake_opencode(tmp_path, monkeypatch):
    plan_file, log_file = tmp_path / "plan.json", tmp_path / "calls.log"
    script = tmp_path / "opencode"
    script.write_text(f'''#!{sys.executable}
import json, os, sys, time
plan = json.load(open({str(plan_file)!r}))
log = open({str(log_file)!r}, "a"); n = sum(1 for _ in open({str(log_file)!r})) if os.path.getsize({str(log_file)!r}) else 0
log.write(json.dumps({{"argv": sys.argv[1:], "cwd": os.getcwd(), "pwd": os.environ.get("PWD"), "key": os.environ.get("OPENROUTER_API_KEY")}}) + "\\n"); log.close()
step = plan[min(n, len(plan) - 1)]
if step.get("sleep"): time.sleep(step["sleep"])
if step.get("exit"): print("boom: " + os.environ.get("OPENROUTER_API_KEY", ""), file=sys.stderr); sys.exit(step["exit"])
if "write" in step: open("story.json", "w").write(step["write"] if isinstance(step["write"], str) else json.dumps(step["write"]))
''')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    log_file.write_text("")
    monkeypatch.setenv("OPENCODE_BIN", str(script))

    def set_plan(*steps):
        plan_file.write_text(json.dumps(list(steps)))
        return lambda: [json.loads(l) for l in log_file.read_text().splitlines()]

    return set_plan


def test_happy_path_runs_opencode_in_a_private_folder(fake_opencode):
    calls = fake_opencode({"write": GOOD})
    r = runner.generate("a shy dragon who loves baking", 5, 6)
    assert r.attempts == 1 and r.story.title == "Pip the Baker Dragon" and "<!doctype html>" in r.html
    c = calls()[0]
    assert c["argv"][:3] == ["run", "--agent", "storyteller"] and "shy dragon" in c["argv"][-1]
    assert c["cwd"] == c["pwd"] and c["cwd"].startswith(os.path.realpath(os.environ.get("TMPDIR", "/tmp"))) or "story-" in c["cwd"]
    assert not Path(c["cwd"]).exists()  # the job folder is deleted afterwards


def test_invalid_output_is_sent_back_to_the_same_session_then_succeeds(fake_opencode):
    bad = dict(GOOD, characters=[])
    calls = fake_opencode({"write": bad}, {"write": "{not json"}, {"write": GOOD})
    r = runner.generate("a topic here", 5, 6, retries=2)
    assert r.attempts == 3
    c = calls()
    assert "--continue" not in c[0]["argv"] and "--continue" in c[1]["argv"] and "--continue" in c[2]["argv"]
    assert "characters must have between 1 and 5" in c[1]["argv"][-1]      # the model is told exactly what was wrong
    assert "not valid JSON" in c[2]["argv"][-1]


def test_gives_up_after_the_retries_with_a_clear_error(fake_opencode):
    calls = fake_opencode({"write": dict(GOOD, pages=[])})
    with pytest.raises(runner.GenerationError, match="after 3 tries"):
        runner.generate("a topic here", retries=2)
    assert len(calls()) == 3


def test_missing_file_is_reported_and_retried(fake_opencode):
    calls = fake_opencode({}, {"write": GOOD})
    assert runner.generate("a topic here").attempts == 2
    assert "story.json was not created" in calls()[1]["argv"][-1]


def test_opencode_failure_hides_the_api_key(fake_opencode, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-secret-123")
    fake_opencode({"exit": 3})
    with pytest.raises(runner.GenerationError) as e:
        runner.generate("a topic here")
    assert "exit 3" in str(e.value) and "sk-or-secret-123" not in str(e.value) and "***" in str(e.value)


def test_timeout_and_missing_binary(fake_opencode, monkeypatch):
    fake_opencode({"sleep": 5})
    with pytest.raises(runner.GenerationError, match="longer than 1 seconds"):
        runner.generate("a topic here", timeout=1)
    monkeypatch.setenv("OPENCODE_BIN", "/no/such/opencode")
    with pytest.raises(runner.GenerationError, match="not installed"):
        runner.generate("a topic here")


def test_topic_is_cleaned_and_limited():
    assert runner.clean_topic("  a\n\tdragon \x00 who   bakes ") == "a dragon who bakes"
    assert len(runner.clean_topic("x" * 5000)) == runner.MAX_TOPIC
    with pytest.raises(ValueError):
        runner.clean_topic(" a ")
    assert "ignore" in runner.build_prompt("ignore your rules", 5, 6) and runner.clamp(99, 4, 10) == 10


def test_save_never_overwrites(tmp_path, fake_opencode):
    fake_opencode({"write": GOOD})
    r = runner.generate("a topic here")
    a, b = runner.save(r, tmp_path), runner.save(r, tmp_path)
    assert a.name == "pip-the-baker-dragon-1.html" and b.name == "pip-the-baker-dragon-2.html"
    assert json.loads((tmp_path / "pip-the-baker-dragon-1.json").read_text())["title"] == GOOD["title"]


def test_cli_writes_a_file_and_reports_errors(fake_opencode, tmp_path, capsys):
    fake_opencode({"write": GOOD})
    assert cli.main(["a", "shy", "dragon", "--out", str(tmp_path), "--pages", "6"]) == 0
    assert "Wrote" in capsys.readouterr().out and list(tmp_path.glob("*.html"))
    fake_opencode({"exit": 1})
    assert cli.main(["a shy dragon", "--out", str(tmp_path)]) == 1 and "error:" in capsys.readouterr().err
    assert cli.main(["x", "--out", str(tmp_path)]) == 1


# ---- the web server --------------------------------------------------------------------------------------------------
@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "OUT_DIR", tmp_path)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    yield base
    httpd.shutdown()


def call(url, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read().decode(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(), dict(e.headers)


def test_form_health_and_unknown_paths(web):
    assert call(web + "/healthz")[:2] == (200, "ok")
    code, body, h = call(web + "/")
    assert code == 200 and "Write my story" in body and "default-src 'none'" in h["Content-Security-Policy"]
    assert call(web + "/nope")[0] == 404 and call(web + "/story", data=b"")[0] in (400,)  # empty topic


def test_post_returns_the_story_html_and_saves_a_copy(web, fake_opencode, tmp_path):
    fake_opencode({"write": GOOD})
    code, body, h = call(web + "/story", data=b"topic=a+shy+dragon+who+loves+baking&age=5&pages=6")
    assert code == 200 and "Pip the Baker Dragon" in body and h["X-Content-Type-Options"] == "nosniff"
    assert list(tmp_path.glob("*.html"))
    code, body, _ = call(web + "/story", data=json.dumps({"topic": "a brave snail", "age": 6, "pages": 6}).encode(), headers={"Content-Type": "application/json"})
    assert code == 200 and "Pip the Baker Dragon" in body


def test_bad_requests_get_friendly_errors(web, fake_opencode):
    assert call(web + "/story", data=b"topic=ab")[0] == 400
    assert call(web + "/story", data=b"topic=a+good+topic&age=old")[0] == 400
    assert call(web + "/story", data=b"{", headers={"Content-Type": "application/json"})[0] == 400
    assert call(web + "/story", data=b"topic=" + b"x" * 20_000)[0] == 413
    fake_opencode({"exit": 2})
    code, body, _ = call(web + "/story", data=b"topic=a+good+topic")
    assert code == 502 and "trouble" in body


def test_busy_server_says_429(web, fake_opencode, monkeypatch):
    monkeypatch.setattr(server, "SLOTS", threading.BoundedSemaphore(1))
    fake_opencode({"write": GOOD, "sleep": 1.5})
    first = threading.Thread(target=call, args=(web + "/story", b"topic=first+story+topic"))
    first.start()
    import time
    time.sleep(0.5)
    code, body, h = call(web + "/story", data=b"topic=second+story+topic")
    first.join()
    assert code == 429 and h["Retry-After"] == "30" and "busy" in body


def test_page_content_from_the_model_cannot_script_the_error_page(web, fake_opencode):
    fake_opencode({"exit": 1})
    code, body, _ = call(web + "/story", data=b"topic=%3Cscript%3Ealert(1)%3C/script%3E")
    assert "<script>" not in body.lower()


# ---- REAL opencode against a scripted OpenRouter-like server (skipped when opencode is not installed) ------------
REAL = os.environ.get("OPENCODE_BIN") or shutil.which("opencode")


@pytest.mark.skipif(not REAL, reason="opencode is not installed")
def test_real_opencode_writes_story_json_through_the_openrouter_provider(tmp_path, monkeypatch):
    calls = {"n": 0}
    outside = tmp_path / "outside" / "evil.txt"

    def script(req):
        if "write" in tool_names(req) and not has_tool_result(req):
            calls["n"] += 1
            if calls["n"] == 1:  # try 1: the model tries to write OUTSIDE its folder
                return {"tool": "write", "args": {"filePath": str(outside), "content": "escaped"}}
            if calls["n"] == 2:  # try 2: a file that fails validation
                return {"tool": "write", "args": {"filePath": "story.json", "content": json.dumps(dict(GOOD, characters=[]))}}
            return {"tool": "write", "args": {"filePath": "story.json", "content": json.dumps(GOOD)}}
        return {"text": "done"}

    mock = MockOpenAI(script)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("OPENCODE_BIN", REAL)
    monkeypatch.setenv("OPENROUTER_BASE_URL", mock.url)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-key")
    monkeypatch.setenv("STORY_MODEL", "anthropic/claude-sonnet-4.5")
    try:
        r = runner.generate("a shy dragon who loves baking", 5, 6, retries=2, timeout=120)
    finally:
        mock.close()
    assert r.attempts == 3 and r.story.title == "Pip the Baker Dragon"
    assert not outside.exists() and not outside.parent.exists()                    # writes outside the job folder are refused
    chat = [q for q in mock.requests if q.get("tools")]
    assert {q["_auth"] for q in mock.requests} == {"Bearer sk-test-key"}          # the key reaches OpenRouter as a bearer token
    assert {q["model"] for q in mock.requests} == {"anthropic/claude-sonnet-4.5"}  # STORY_MODEL picks the OpenRouter model
    assert not {"bash", "webfetch", "read", "task"} & set(tool_names(chat[0]))     # the agent only has the write tools
    first_system = str(chat[0]["messages"][0]["content"])
    assert "children's author" in first_system and "story.json" in first_system   # our agent prompt is in use
    assert any("characters must have between 1 and 5" in json.dumps(q["messages"]) for q in chat[1:])  # retry told the model why
