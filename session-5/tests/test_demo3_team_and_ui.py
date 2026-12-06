import asyncio
import os
import threading
import time
from contextlib import AsyncExitStack
from types import SimpleNamespace

import pytest
import uvicorn
from agno.models.openrouter import OpenRouter
from agno.models.response import ToolExecution
from agno.run.agent import RunOutput
from agno.run.team import TeamRunOutput
from streamlit.testing.v1 import AppTest

from demo3_receptionist import server, team
from demo3_receptionist.auth import issue_token
from demo3_receptionist.server import mcp

PORT = 8793
APP = str(__import__("pathlib").Path(__file__).resolve().parent.parent / "demo3_receptionist" / "app.py")


@pytest.fixture(scope="module", autouse=True)
def office_server():
    team.URL = f"http://127.0.0.1:{PORT}/mcp"
    s = uvicorn.Server(uvicorn.Config(mcp.streamable_http_app(host="127.0.0.1"), host="127.0.0.1", port=PORT, log_level="warning"))
    threading.Thread(target=s.run, daemon=True).start()
    for _ in range(100):
        if s.started:
            break
        time.sleep(0.05)
    yield
    s.should_exit = True


def test_every_server_tool_belongs_to_exactly_one_agent():
    server_tools = {t.name for t in asyncio.run(_list_tools())}
    assigned = [t for spec in team.SPECIALISTS.values() for t in spec["tools"]] + team.LEAD_TOOLS
    assert len(assigned) == len(set(assigned)), "a tool is given to two agents"
    assert set(assigned) == server_tools


async def _list_tools():
    from mcp.client import Client
    import httpx
    from mcp.client.streamable_http import streamable_http_client

    http = httpx.AsyncClient(headers={"Authorization": f"Bearer {issue_token('riley')}"})
    async with Client(streamable_http_client(team.URL, http_client=http)) as c:
        return (await c.list_tools()).tools


def test_team_is_built_with_one_filtered_toolbox_per_agent():
    async def go():
        async with AsyncExitStack() as stack:
            t = await team.build(issue_token("dana"), stack, model=OpenRouter(id="test/model", api_key="x"))
            names = {m.name: set(m.tools[0].functions) for m in t.members}
            return names, set(t.tools[0].functions), t.name

    names, lead, name = asyncio.run(go())
    assert name == "Front Desk Team" and set(names) == set(team.SPECIALISTS)
    for member, expected in team.SPECIALISTS.items():
        assert names[member] == set(expected["tools"]), member
    assert lead == set(team.LEAD_TOOLS)


def test_run_summary_shows_who_did_what_and_flags_denials():
    ok = ToolExecution(tool_name="find_staff", tool_args={"query": "sam"}, result='[{"name": "Sam Okafor"}]')
    no = ToolExecution(tool_name="book_room", tool_args={"room_name": "Ember"}, result="Permission denied: the 'visitor' role cannot use book_room", tool_call_error=True)
    run = TeamRunOutput(content="done", tools=[ToolExecution(tool_name="whoami", result="{}")],
                        member_responses=[RunOutput(agent_name="Directory & Packages", tools=[ok]), RunOutput(agent_name="Room Booking", tools=[no])])
    steps = team.summarize_run(run)
    assert [(s["agent"], s["tool"], s["denied"]) for s in steps] == [
        ("Front Desk Team", "whoami", False), ("Directory & Packages", "find_staff", False), ("Room Booking", "book_room", True)]
    assert team.summarize_run(SimpleNamespace()) == []  # tolerant of runs with nothing in them


def test_history_is_added_to_the_prompt():
    assert team.with_history("hello", None) == "hello"
    p = team.with_history("and tomorrow?", [{"role": "user", "content": "Book Aurora"}, {"role": "assistant", "content": "Booked"}])
    assert "User: Book Aurora" in p and "Assistant: Booked" in p and p.endswith("and tomorrow?")


# ---- Streamlit UI (the team is stubbed: the UI logic is what is under test) -----------------------------------------
@pytest.fixture
def stubbed(monkeypatch):
    calls = []

    def fake_ask(token, message, history=None, **trace_ids):
        calls.append({"token": token, "message": message, "history": list(history or []), **trace_ids})
        return {"answer": f"echo: {message}", "steps": [
            {"agent": "Room Booking", "tool": "book_room", "args": {"room_name": "Aurora"}, "result": "Permission denied", "denied": True}]}

    monkeypatch.setattr(team, "ask_sync", fake_ask)
    monkeypatch.setattr(server, "is_up", lambda url: True)  # don't start a second server
    return calls


def test_app_signs_in_as_a_persona_and_chats(stubbed):
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    assert at.sidebar.selectbox[0].value == "kiosk" and "visitor" in " ".join(m.value for m in at.sidebar.markdown)
    assert [t.label for t in at.tabs] == ["Chat"]  # no dashboards for a visitor

    at.chat_input[0].set_value("Hello there").run()
    assert not at.exception
    assert any("echo: Hello there" in m.value for m in at.markdown)
    sent = stubbed[-1]
    assert sent["message"] == "Hello there" and sent["history"] == []
    import jwt
    claims = jwt.decode(sent["token"], options={"verify_signature": False})
    assert claims["sub"] == "kiosk" and claims["role"] == "visitor" and claims["aud"] == "office-mcp"

    at.chat_input[0].set_value("And again").run()
    assert len(stubbed[-1]["history"]) == 2  # earlier turn is passed along
    # Langfuse grouping: same person and conversation across turns
    assert stubbed[-1]["user_id"] == "kiosk" and stubbed[-1]["role"] == "visitor"
    assert stubbed[-1]["session_id"] == sent["session_id"]


def test_switching_persona_changes_the_token_and_resets_the_chat(stubbed):
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.chat_input[0].set_value("hi").run()
    at.sidebar.selectbox[0].select("riley").run()
    assert not at.exception and len(at.chat_message) == 0                    # new person, new conversation
    assert [t.label for t in at.tabs] == ["Chat", "Today's desk", "Audit log"]  # receptionist dashboards appear
    at.chat_input[0].set_value("who is expected?").run()
    import jwt
    assert jwt.decode(stubbed[-1]["token"], options={"verify_signature": False})["role"] == "receptionist"


def test_app_shows_errors_instead_of_crashing(monkeypatch):
    monkeypatch.setattr(server, "is_up", lambda url: True)
    monkeypatch.setattr(team, "ask_sync", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no api key")))
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.chat_input[0].set_value("hi").run()
    assert not at.exception and any("no api key" in e.value for e in at.error)


def test_usage_adds_up_the_lead_and_every_specialist():
    """Agno's team-level metrics only cover the lead; specialists' LLM calls sit on their own runs (found by comparing with Langfuse)."""
    def run(i, o, cost, members=()):
        return SimpleNamespace(metrics=SimpleNamespace(input_tokens=i, output_tokens=o, total_tokens=i + o, cost=cost), member_responses=list(members))

    nested = run(10, 1, 0.001)
    usage = team.summarize_usage(run(100, 10, 0.01, [run(50, 5, 0.005, [nested]), run(20, 2, None)]))
    assert usage["input_tokens"] == 180 and usage["output_tokens"] == 18 and usage["total_tokens"] == 198
    assert usage["cost"] == pytest.approx(0.016)
    assert team.summarize_usage(SimpleNamespace(metrics=None, member_responses=None))["cost"] is None
