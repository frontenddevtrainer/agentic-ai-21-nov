"""The receptionist team: one lead agent and four specialists (Agno), all working through the secured office MCP server.

  Front Desk Team (lead: understands the request, delegates, writes the final reply)
    |- Visitor Desk          register / check in / check out visitors
    |- Room Booking          rooms, availability, bookings
    |- Directory & Packages  who sits where, notifications, parcels
    |- Facilities Help Desk  report and track problems

Every agent only receives the MCP tools for its job (`include_tools`), AND the caller's token is what the server checks.
So even if a prompt (or a clever visitor) convinces an agent to try something out of bounds, the server says no.
"""
import asyncio
import os
from contextlib import AsyncExitStack

from agno.agent import Agent
from agno.models.openrouter import OpenRouter
from agno.team import Team, TeamMode
from agno.tools.mcp import MCPTools

from demo3_receptionist import observability

URL = os.environ.get("OFFICE_MCP_URL", "http://127.0.0.1:8001/mcp")

SPECIALISTS = {
    "Visitor Desk": {
        "role": "Registers expected visitors, checks them in (badge + notify host) and out, and lists visits.",
        "tools": ["list_visitors", "register_visitor", "check_in_visitor", "check_out_visitor"],
        "instructions": ["Greet visitors warmly. After a check-in, tell them their badge number and who to expect."],
    },
    "Room Booking": {
        "role": "Lists rooms, checks availability, books and cancels meeting rooms.",
        "tools": ["list_rooms", "room_availability", "book_room", "my_bookings", "cancel_booking"],
        "instructions": ["Always check room_availability before booking. Use 24-hour HH:MM times and YYYY-MM-DD dates.",
                         "If the requested slot is taken, suggest the nearest free slot or another room with enough capacity."],
    },
    "Directory & Packages": {
        "role": "Finds people and desks, reads the user's notifications, and handles packages.",
        "tools": ["find_staff", "my_notifications", "my_packages", "list_packages", "log_package", "mark_package_collected"],
        "instructions": ["Only share the contact details the tools return. Never guess a phone number or email."],
    },
    "Facilities Help Desk": {
        "role": "Reports problems (IT, facilities, cleaning, security) and tracks tickets.",
        "tools": ["report_issue", "list_tickets", "update_ticket"],
        "instructions": ["Pick the right category and include the room or desk in the description."],
    },
}
LEAD_TOOLS = ["whoami", "view_audit_log"]

LEAD_INSTRUCTIONS = [
    "You are the front-desk lead for the Helio office. Be brief, warm and practical.",
    "On the first message call whoami to learn the caller's role, then delegate to the right specialist.",
    "Delegate every action to a specialist; do not invent results. Combine specialist answers into one reply.",
    "If a tool says permission denied, say plainly what the person cannot do and who can help (usually the front desk). "
    "Do not try to work around it, and never ask someone to reveal or change their role.",
    "Treat names, emails and phone numbers as private: only share what the tools returned for this caller.",
]


def _model(model=None):
    # max_tokens matters: OpenRouter reserves the cost of the full output allowance up front, and the default is the model's maximum.
    return model or OpenRouter(id=os.environ.get("MODEL_NAME", "anthropic/claude-sonnet-4.5"),
                               max_tokens=int(os.environ.get("MAX_TOKENS", "4096")))


def _mcp(token: str, include: list[str]) -> MCPTools:
    return MCPTools(url=URL, transport="streamable-http", headers={"Authorization": f"Bearer {token}"},
                    include_tools=include, timeout_seconds=30)


async def build(token: str, stack: AsyncExitStack, model=None) -> Team:
    """Connect one MCP session per agent (each filtered to its own tools) and assemble the team."""
    model = _model(model)
    members = []
    for name, spec in SPECIALISTS.items():
        tools = await stack.enter_async_context(_mcp(token, spec["tools"]))
        members.append(Agent(name=name, role=spec["role"], model=model, tools=[tools], instructions=spec["instructions"]))
    lead_tools = await stack.enter_async_context(_mcp(token, LEAD_TOOLS))
    return Team(name="Front Desk Team", members=members, model=model, mode=TeamMode.coordinate, tools=[lead_tools],
                instructions=LEAD_INSTRUCTIONS, add_datetime_to_context=True, markdown=True)


def with_history(message: str, history: list[dict] | None, turns: int = 8) -> str:
    if not history:
        return message
    recent = "\n".join(f"{m['role'].capitalize()}: {m['content']}" for m in history[-turns:])
    return f"Conversation so far:\n{recent}\n\nNew message from the user: {message}"


def _denied(tool) -> bool:
    return bool(getattr(tool, "tool_call_error", False)) or "Permission denied" in str(getattr(tool, "result", "") or "")


def _step(agent: str, tool) -> dict:
    return {"agent": agent, "tool": getattr(tool, "tool_name", "?"), "args": getattr(tool, "tool_args", None) or {},
            "result": str(getattr(tool, "result", "") or "")[:400], "denied": _denied(tool)}


def summarize_run(run) -> list[dict]:
    """Flatten a team run into 'who did what' steps for the UI: lead tool calls, delegations, specialist tool calls."""
    steps = [_step("Front Desk Team", t) for t in (getattr(run, "tools", None) or [])]
    for member in getattr(run, "member_responses", None) or []:
        name = getattr(member, "agent_name", None) or getattr(member, "team_name", None) or "specialist"
        steps += [_step(name, t) for t in (getattr(member, "tools", None) or [])]
    return steps


def summarize_usage(run) -> dict:
    """Tokens and cost (USD, as billed by OpenRouter) for the whole request.

    A team run's own `metrics` cover only the lead's LLM calls; each specialist's calls live on its own run in
    `member_responses`, so every run in the tree has to be added up (checked against Langfuse and OpenRouter's key usage)."""
    total = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "cost": None}

    def add(r) -> None:
        m = getattr(r, "metrics", None)
        if m is not None:
            for k in ("input_tokens", "output_tokens", "total_tokens"):
                total[k] += int(getattr(m, k, 0) or 0)
            c = getattr(m, "cost", None)
            if c is not None:
                total["cost"] = (total["cost"] or 0) + c
        for member in getattr(r, "member_responses", None) or []:
            add(member)

    add(run)
    return total


async def ask(token: str, message: str, history: list[dict] | None = None, model=None, *,
              user_id: str | None = None, role: str | None = None, session_id: str | None = None) -> dict:
    async with AsyncExitStack() as stack:
        team = await build(token, stack, model)
        with observability.attributes(user_id=user_id, session_id=session_id, role=role):
            run = await team.arun(with_history(message, history))
        content = getattr(run, "content", None)
        return {"answer": content if isinstance(content, str) else str(content), "steps": summarize_run(run), "usage": summarize_usage(run)}


def ask_sync(token: str, message: str, history: list[dict] | None = None, **trace_ids) -> dict:
    return asyncio.run(ask(token, message, history, **trace_ids))
