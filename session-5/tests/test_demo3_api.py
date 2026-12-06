"""FastAPI layer for demo 3. The team itself is stubbed: these tests cover auth, sessions and the receptionist-only views."""
import pytest
from fastapi.testclient import TestClient

from demo3_receptionist import api, server, team


@pytest.fixture
def client(monkeypatch):
    calls = []

    async def fake_ask(token, message, history=None, model=None, **trace_ids):
        calls.append({"token": token, "message": message, "history": list(history or []), **trace_ids})
        return {"answer": f"echo: {message}", "steps": [{"agent": "Front Desk Team", "tool": "whoami", "args": {}, "result": "ok", "denied": False}],
                "usage": {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120, "cost": 0.01}}

    monkeypatch.setattr(team, "ask", fake_ask)
    monkeypatch.setattr(server, "is_up", lambda url: True)  # don't start an embedded office server
    api._sessions.clear()
    with TestClient(api.app) as c:
        c.calls = calls
        yield c


def login(client, user):
    return {"Authorization": f"Bearer {client.post('/token', json={'user': user}).json()['access_token']}"}


def test_token_and_me(client):
    r = client.post("/token", json={"user": "dana"})
    assert r.status_code == 200 and r.json()["role"] == "employee"
    assert client.get("/me", headers=login(client, "riley")).json() == {"user": "riley", "role": "receptionist"}
    assert client.post("/token", json={"user": "mallory"}).status_code == 404


def test_chat_requires_a_valid_token(client):
    assert client.post("/chat", json={"message": "hi"}).status_code == 401
    assert client.post("/chat", json={"message": "hi"}, headers={"Authorization": "Bearer nope"}).status_code == 401


def test_chat_passes_token_through_and_keeps_history(client):
    h = login(client, "dana")
    first = client.post("/chat", json={"message": "hello"}, headers=h).json()
    assert first["answer"] == "echo: hello" and first["steps"][0]["tool"] == "whoami"
    assert client.calls[0]["token"] == h["Authorization"].split()[1]
    assert (client.calls[0]["user_id"], client.calls[0]["role"], client.calls[0]["session_id"]) == ("dana", "employee", first["session_id"])

    sid = first["session_id"]
    client.post("/chat", json={"message": "again", "session_id": sid}, headers=h)
    assert [m["content"] for m in client.calls[1]["history"]] == ["hello", "echo: hello"]
    assert len(client.get(f"/chat/{sid}", headers=h).json()["messages"]) == 4

    assert client.delete(f"/chat/{sid}", headers=h).status_code == 204
    assert client.post("/chat", json={"message": "x", "session_id": sid}, headers=h).status_code == 404


def test_usage_is_reported_per_message_and_summed_per_session(client):
    h = login(client, "dana")
    first = client.post("/chat", json={"message": "a"}, headers=h).json()
    assert first["usage"] == {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120, "cost": 0.01}
    second = client.post("/chat", json={"message": "b", "session_id": first["session_id"]}, headers=h).json()
    assert second["usage"]["total_tokens"] == 120
    assert second["session_usage"] == {"input_tokens": 200, "output_tokens": 40, "total_tokens": 240, "cost": 0.02}


def test_sessions_are_private(client):
    sid = client.post("/chat", json={"message": "secret"}, headers=login(client, "dana")).json()["session_id"]
    other = login(client, "kiosk")
    assert client.get(f"/chat/{sid}", headers=other).status_code == 404
    assert client.post("/chat", json={"message": "x", "session_id": sid}, headers=other).status_code == 404


def test_desk_and_audit_are_receptionist_only(client):
    assert client.get("/desk", headers=login(client, "dana")).status_code == 403
    r = client.get("/desk", headers=login(client, "riley"))
    assert r.status_code == 200 and set(r.json()) == {"visitors", "bookings", "packages", "tickets"}
    assert client.get("/audit", headers=login(client, "riley")).status_code == 200


def test_team_failure_is_a_502(client, monkeypatch):
    async def boom(*a, **k):
        raise RuntimeError("no key")

    monkeypatch.setattr(team, "ask", boom)
    r = client.post("/chat", json={"message": "hi"}, headers=login(client, "dana"))
    assert r.status_code == 502 and "no key" in r.json()["detail"]
