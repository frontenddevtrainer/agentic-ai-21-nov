import json

import pytest

pytest.importorskip("langfuse")

import demo  # noqa: E402


def fake_llm(monkeypatch, judge_reply):
    """Replace the model calls: the app answers with a fixed sentence, the judge with `judge_reply`."""
    calls = []

    def ask(model, system, user):
        calls.append((model, system, user))
        return judge_reply if system == demo.JUDGE_PROMPT else "Tiny bits of air bounce blue light around, like a pinball."

    monkeypatch.setattr(demo, "ask", ask)
    return calls


def test_parse_judge_handles_chatter_and_out_of_range_scores():
    assert demo.parse_judge('Sure!\n{"simple": 4, "correct": 5, "reason": "clear"}') == {"simple": 4, "correct": 5, "reason": "clear"}
    assert demo.parse_judge('{"simple": 9, "correct": 0, "reason": "x"}')["simple"] == 5 and demo.parse_judge('{"simple": 9, "correct": 0}')["correct"] == 1
    with pytest.raises(AttributeError):
        demo.parse_judge("no json here")


def test_judge_returns_two_scores_with_the_reason(monkeypatch):
    calls = fake_llm(monkeypatch, '{"simple": 4, "correct": 3, "reason": "a bit vague"}')
    out = demo.judge(input="Why is the sky blue?", output="Because.", expected_output="Air scatters blue light.")
    assert [(e.name, e.value, e.comment) for e in out] == [("simple", 4, "a bit vague"), ("correct", 3, "a bit vague")]
    model, system, user = calls[0]
    assert model == demo.JUDGE_MODEL and "REFERENCE: Air scatters blue light." in user and "ANSWER: Because." in user


def test_a_broken_judge_reply_is_reported_not_hidden(monkeypatch):
    fake_llm(monkeypatch, "I refuse")
    out = demo.judge(input="q", output="a", expected_output="r")
    assert out.name == "judge_failed" and out.value is True and out.comment == "I refuse"


def test_each_prompt_variant_reaches_the_app_model(monkeypatch):
    calls = fake_llm(monkeypatch, "{}")
    for name in demo.PROMPTS:
        demo.make_task(name)(item={"input": "Why is the sky blue?"})
    assert [(c[0], c[1]) for c in calls] == [(demo.APP_MODEL, demo.PROMPTS["basic"]), (demo.APP_MODEL, demo.PROMPTS["better"])]


def test_whole_demo_runs_locally_without_langfuse_keys(monkeypatch, capsys):
    for k in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"):
        monkeypatch.delenv(k, raising=False)
    calls = fake_llm(monkeypatch, '{"simple": 5, "correct": 4, "reason": "nice"}')
    demo.main(["--prompt", "better"])
    out = capsys.readouterr().out
    assert "running locally" in out and "5 items" in out and "simple: 5.000" in out and "correct: 4.000" in out
    assert sum(1 for c in calls if c[1] == demo.JUDGE_PROMPT) == len(demo.QUESTIONS) == sum(1 for c in calls if c[1] == demo.PROMPTS["better"])


def test_real_openai_client_path_against_a_local_fake_server(monkeypatch, capsys):
    """No monkeypatching of `ask`: the real client (Langfuse's OpenAI wrapper) talks HTTP to a local server shaped like OpenRouter."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    seen = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, self.headers["Authorization"], req["model"], req["messages"][0]["content"]))
            is_judge = req["messages"][0]["content"] == demo.JUDGE_PROMPT
            text = '{"simple": 4, "correct": 5, "reason": "ok"}' if is_judge else "Air bounces blue light around."
            body = json.dumps({"id": "x", "object": "chat.completion", "created": 1, "model": req["model"],
                               "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": text}}],
                               "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        monkeypatch.setenv("OPENROUTER_BASE_URL", f"http://127.0.0.1:{httpd.server_address[1]}/v1")
        monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
        for k in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"):
            monkeypatch.delenv(k, raising=False)
        demo.main(["--prompt", "basic"])
    finally:
        httpd.shutdown()
    assert "simple: 4.000" in capsys.readouterr().out
    assert {s[0] for s in seen} == {"/v1/chat/completions"} and {s[1] for s in seen} == {"Bearer sk-or-test"}
    assert {s[2] for s in seen} == {demo.APP_MODEL, demo.JUDGE_MODEL} and len(seen) == 2 * len(demo.QUESTIONS)
