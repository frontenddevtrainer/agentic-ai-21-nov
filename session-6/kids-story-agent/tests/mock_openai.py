"""A scripted OpenAI-compatible chat server (what OpenRouter looks like to opencode).

`script(request_json) -> dict` returns either {"text": "..."} or {"tool": name, "args": {...}} for each call, so a test can
play the part of the model without any network or key. Responses are streamed as server-sent events, like the real thing.
"""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _chunk(delta: dict, finish: str | None = None) -> bytes:
    body = {"id": "chatcmpl-mock", "object": "chat.completion.chunk", "created": int(time.time()), "model": "mock",
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
    return f"data: {json.dumps(body)}\n\n".encode()


class MockOpenAI:
    def __init__(self, script):
        self.script, self.requests = script, []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):  # quiet
                pass

            def do_POST(self):
                req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                req["_auth"] = self.headers.get("Authorization")
                outer.requests.append(req)
                reply = outer.script(req)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                w = self.wfile.write
                w(_chunk({"role": "assistant", "content": ""}))
                if "tool" in reply:
                    w(_chunk({"tool_calls": [{"index": 0, "id": f"call_{len(outer.requests)}", "type": "function",
                                              "function": {"name": reply["tool"], "arguments": json.dumps(reply["args"])}}]}))
                    w(_chunk({}, "tool_calls"))
                else:
                    w(_chunk({"content": reply["text"]}))
                    w(_chunk({}, "stop"))
                usage = {"id": "chatcmpl-mock", "object": "chat.completion.chunk", "created": int(time.time()), "model": "mock",
                         "choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20}}
                w(f"data: {json.dumps(usage)}\n\n".encode())
                w(b"data: [DONE]\n\n")

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()


def tool_names(req: dict) -> list[str]:
    return [t["function"]["name"] for t in req.get("tools") or []]


def has_tool_result(req: dict) -> bool:
    """True when the model is being shown the result of the tool it just called (the LAST message), as opposed to a
    fresh turn in a continued conversation whose earlier history also contains tool results."""
    msgs = req.get("messages", [])
    return bool(msgs) and msgs[-1].get("role") == "tool"
