"""Streamlit chat for the receptionist team.

  streamlit run demo3_receptionist/app.py          (from mcp-demos/, venv active, OPENROUTER_API_KEY in .env)

Pick who you are in the sidebar. The app mints a token for that person; the team talks to the office server with it,
so the same sentence gets different answers for a lobby visitor, an employee and the receptionist.
"""
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from common import audit  # noqa: E402
from demo3_receptionist import auth, data, observability, server, team  # noqa: E402

load_dotenv(ROOT / ".env")
observability.setup()  # Langfuse tracing when LANGFUSE_* keys are set (idempotent across Streamlit reruns)

CAN_DO = {
    "visitor": ["Find who to see and where they sit", "See rooms and when they are free", "Check in for an expected visit"],
    "employee": ["Everything a visitor can", "Book and cancel your rooms", "Register your guests", "See your packages, notifications and tickets",
                 "Report problems", "Staff email and extension"],
    "receptionist": ["Everything an employee can", "See and manage all visitors, bookings, packages and tickets",
                     "Staff mobile numbers", "Read the audit log"],
}
EXAMPLES = {
    "kiosk": ["Hi, I'm Jordan Lee - I'm here to see Sam.", "Where does Elena from HR sit?", "Is the Delta boardroom free this afternoon?",
              "Please book Aurora for me at 3pm."],
    "dana": ["Book Aurora tomorrow from 14:00 to 15:00 for 'Roadmap follow-up'.", "Do I have any packages or visitors today?",
             "The projector in Boreal is broken - please report it.", "What is Priya's mobile number?"],
    "riley": ["Who is expected today and who has already checked in?", "A DHL package just arrived for Sam - log it and let him know.",
              "Show me all open tickets and mark the cold-room one resolved.", "Register Alex Kim from Initech to see Marcus at 16:00."],
}


@st.cache_resource
def ensure_server() -> str:
    """One command is enough in class: start the office server inside this process unless one is already running."""
    if server.is_up(team.URL):
        return "external"
    server.start_in_thread()
    return "embedded"


def reset_chat() -> None:
    st.session_state.messages = []
    st.session_state.pop("trace_session", None)


def show_steps(steps: list[dict]) -> None:
    if not steps:
        return
    with st.expander(f"Behind the scenes ({len(steps)} tool calls)"):
        for s in steps:
            mark = ":red[denied]" if s["denied"] else ":green[ok]"
            st.markdown(f"**{s['agent']}** called `{s['tool']}` {mark}")
            if s["args"]:
                st.code(str(s["args"]), language="json")
            if s["result"]:
                st.caption(s["result"])


st.set_page_config(page_title="Helio front desk", page_icon="🛎️", layout="wide")
mode = ensure_server()

with st.sidebar:
    st.header("Who are you?")
    user = st.selectbox("Sign in as", list(auth.PERSONAS), format_func=auth.PERSONAS.get, key="user", on_change=reset_chat)
    role = auth.USERS[user]
    st.markdown(f"Role: **{role}**")
    st.markdown("\n".join(f"- {c}" for c in CAN_DO[role]))
    st.divider()
    st.caption("Try one:")
    for ex in EXAMPLES[user]:
        if st.button(ex, key=f"ex-{user}-{ex}", use_container_width=True):
            st.session_state.queued = ex
    st.divider()
    if st.button("New conversation", use_container_width=True):
        reset_chat()
    st.caption(f"Office server: {mode} at {team.URL}")

st.title("🛎️ Helio front desk")
chat_tab, *extra = st.tabs(["Chat"] + (["Today's desk", "Audit log"] if role == "receptionist" else []))

with chat_tab:
    st.session_state.setdefault("messages", [])
    for m in st.session_state.messages:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
            show_steps(m.get("steps", []))

    prompt = st.chat_input("How can we help?") or st.session_state.pop("queued", None)
    if prompt:
        st.session_state.messages.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)
        with st.chat_message("assistant"):
            try:
                with st.spinner("The front desk team is on it..."):
                    st.session_state.setdefault("trace_session", uuid.uuid4().hex)
                    result = team.ask_sync(auth.issue_token(user), prompt, st.session_state.messages[:-1],
                                           user_id=user, role=role, session_id=st.session_state.trace_session)
                st.markdown(result["answer"])
                show_steps(result["steps"])
                st.session_state.messages.append({"role": "assistant", "content": result["answer"], "steps": result["steps"]})
            except Exception as e:  # missing key, server down, model error ...
                st.error(f"Sorry, something went wrong: {e}")
                st.caption("Check OPENROUTER_API_KEY and MODEL_NAME in .env, and that the office server is reachable.")
                st.session_state.messages.pop()

if extra:  # receptionist-only dashboards (read straight from the office database)
    with extra[0]:
        c1, c2 = st.columns(2)
        c1.subheader("Visitors")
        c1.dataframe(data.rows("SELECT name, company, host_username AS host, expected_at, status, badge FROM visitors ORDER BY day, expected_at"), hide_index=True)
        c2.subheader("Room bookings")
        c2.dataframe(data.rows("SELECT r.name AS room, b.day, b.start, b.end, b.title, b.booked_by FROM bookings b JOIN rooms r ON r.id=b.room_id ORDER BY b.day, b.start"), hide_index=True)
        c1.subheader("Packages")
        c1.dataframe(data.rows("SELECT recipient_username AS recipient, carrier, arrived_on, status FROM packages ORDER BY id"), hide_index=True)
        c2.subheader("Tickets")
        c2.dataframe(data.rows("SELECT id, category, description, reported_by, status FROM tickets ORDER BY id"), hide_index=True)
    with extra[1]:
        st.dataframe(audit.recent(50), hide_index=True)
