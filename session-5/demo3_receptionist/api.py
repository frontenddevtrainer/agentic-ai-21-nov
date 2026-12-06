"""FastAPI layer for the receptionist team - the same front desk as app.py, but over HTTP.

  uvicorn demo3_receptionist.api:app --reload --port 8000      (from session-5/, venv active, OPENROUTER_API_KEY in .env)
  open http://127.0.0.1:8000/docs

Flow:
  1. POST /token {"user": "dana"}            -> a JWT for that demo persona (kiosk / dana / riley)
  2. POST /chat  {"message": "..."}           with  Authorization: Bearer <token>
     -> {"session_id", "answer", "steps"};  send the session_id back to continue the conversation.

The API never decides what someone may do: it passes the caller's token through to the office MCP server,
which checks scopes per tool exactly as it does for the Streamlit app.
"""
import sys
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402
from fastapi import Depends, FastAPI, HTTPException, status  # noqa: E402
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from common import audit  # noqa: E402
from demo3_receptionist import auth, data, observability, server, team  # noqa: E402

load_dotenv(ROOT / ".env")

MAX_SESSIONS = 500  # in-memory chat history; oldest sessions are dropped first


# ---------- models ----------

class TokenRequest(BaseModel):
    user: str = Field(examples=["dana"], description="Demo persona: kiosk, dana or riley")


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: str
    role: str


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000, examples=["Book Aurora tomorrow from 14:00 to 15:00 for 'Roadmap follow-up'."])
    session_id: str | None = Field(None, description="Omit to start a new conversation")


class Step(BaseModel):
    agent: str
    tool: str
    args: dict
    result: str
    denied: bool


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cost: float | None = Field(None, description="USD as billed by OpenRouter; null if the provider did not report it")


class ChatResponse(BaseModel):
    session_id: str
    answer: str
    steps: list[Step]
    usage: Usage
    session_usage: Usage = Field(description="Running total for this conversation")


class Caller(BaseModel):
    user: str
    role: str
    token: str


# ---------- app + auth ----------

@asynccontextmanager
async def lifespan(_: FastAPI):
    # Same convenience as app.py: use a running office server, otherwise start one in this process.
    app.state.tracing = observability.setup()  # Langfuse, when LANGFUSE_* keys are set
    if server.is_up(team.URL):
        app.state.office_server = "external"
    else:
        server.start_in_thread()
        app.state.office_server = "embedded"
    yield
    observability.shutdown()


app = FastAPI(title="Helio front desk API", version="1.0", lifespan=lifespan,
              description="Chat with the Agno front-desk team. Get a token from /token, then call /chat.")
_bearer = HTTPBearer(auto_error=False)
_verifier = auth.verifier()
_sessions: dict[str, dict] = {}  # session_id -> {"user": str, "messages": [{"role", "content"}]}


async def current_caller(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> Caller:
    unauthorized = HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing or invalid bearer token",
                                 headers={"WWW-Authenticate": "Bearer"})
    if creds is None:
        raise unauthorized
    tok = await _verifier.verify_token(creds.credentials)
    if tok is None:
        raise unauthorized
    return Caller(user=tok.client_id, role=tok.claims["role"], token=creds.credentials)


def receptionist(caller: Caller = Depends(current_caller)) -> Caller:
    if caller.role != "receptionist":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the receptionist can see this")
    return caller


# ---------- endpoints ----------

@app.get("/health")
def health() -> dict:
    return {"status": "ok", "office_server": getattr(app.state, "office_server", "unknown"), "office_url": team.URL,
            "tracing": getattr(app.state, "tracing", False)}


@app.get("/personas")
def personas() -> list[dict]:
    return [{"user": u, "label": label, "role": auth.USERS[u]} for u, label in auth.PERSONAS.items()]


@app.post("/token", response_model=TokenResponse)
def token(req: TokenRequest) -> TokenResponse:
    """Demo sign-in, like the sidebar picker in app.py. A real deployment would sit behind your identity provider."""
    if req.user not in auth.USERS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown user; choose from {sorted(auth.USERS)}")
    return TokenResponse(access_token=auth.issue_token(req.user), user=req.user, role=auth.USERS[req.user])


@app.get("/me", response_model=Caller, response_model_exclude={"token"})
def me(caller: Caller = Depends(current_caller)) -> Caller:
    return caller


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, caller: Caller = Depends(current_caller)) -> ChatResponse:
    sid = req.session_id or uuid.uuid4().hex
    session = _sessions.get(sid)
    if session is None:
        if req.session_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown session_id; omit it to start a new conversation")
        while len(_sessions) >= MAX_SESSIONS:
            _sessions.pop(next(iter(_sessions)))
        session = _sessions[sid] = {"user": caller.user, "messages": [], "usage": Usage()}
    elif session["user"] != caller.user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown session_id")  # don't reveal other people's sessions

    try:
        result = await team.ask(caller.token, req.message, session["messages"],
                                user_id=caller.user, role=caller.role, session_id=sid)
    except Exception as e:  # missing key, office server down, model error ...
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"The front desk team failed: {e}") from e

    session["messages"] += [{"role": "user", "content": req.message}, {"role": "assistant", "content": result["answer"]}]
    usage = Usage(**result.get("usage", {}))
    total = session["usage"]
    session["usage"] = Usage(input_tokens=total.input_tokens + usage.input_tokens, output_tokens=total.output_tokens + usage.output_tokens,
                             total_tokens=total.total_tokens + usage.total_tokens,
                             cost=None if total.cost is None and usage.cost is None else (total.cost or 0) + (usage.cost or 0))
    return ChatResponse(session_id=sid, answer=result["answer"], steps=result["steps"], usage=usage, session_usage=session["usage"])


@app.get("/chat/{session_id}")
def history(session_id: str, caller: Caller = Depends(current_caller)) -> dict:
    session = _sessions.get(session_id)
    if session is None or session["user"] != caller.user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown session_id")
    return {"session_id": session_id, "messages": session["messages"]}


@app.delete("/chat/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def end_chat(session_id: str, caller: Caller = Depends(current_caller)) -> None:
    session = _sessions.get(session_id)
    if session is None or session["user"] != caller.user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown session_id")
    del _sessions[session_id]


@app.get("/desk")
def desk(_: Caller = Depends(receptionist)) -> dict:
    """Receptionist dashboard: the 'Today's desk' tab of app.py."""
    return {
        "visitors": data.rows("SELECT name, company, host_username AS host, expected_at, status, badge FROM visitors ORDER BY day, expected_at"),
        "bookings": data.rows("SELECT r.name AS room, b.day, b.start, b.end, b.title, b.booked_by FROM bookings b "
                              "JOIN rooms r ON r.id=b.room_id ORDER BY b.day, b.start"),
        "packages": data.rows("SELECT recipient_username AS recipient, carrier, arrived_on, status FROM packages ORDER BY id"),
        "tickets": data.rows("SELECT id, category, description, reported_by, status FROM tickets ORDER BY id"),
    }


@app.get("/audit")
def audit_log(limit: int = 50, _: Caller = Depends(receptionist)) -> list[dict]:
    return audit.recent(limit)
