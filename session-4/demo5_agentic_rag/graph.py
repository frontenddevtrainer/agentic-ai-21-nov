"""Demo 5 - Agentic (self-correcting) RAG with LangGraph.

  guard -> router --chat--> direct --------------------------------------------> END
              |
            search
              v
            plan (split into sub-questions) -> retrieve -> grade --relevant--> generate -> END
                                                   ^          |
                                                   |      nothing relevant
                                                   +-- rewrite <-- (max 2 tries) --> abstain -> END

guard     masks PII / secrets in the question before anything leaves the process (see guardrails.py)
router    decides whether retrieval is needed at all
plan      splits multi-part questions so each part is searched separately
grade     the model checks each retrieved chunk and keeps only the relevant ones
rewrite   if nothing relevant came back, try different search wording
abstain   after the retries are used up, say "I don't know" instead of guessing

Data-leak guardrail: the question (guard) and every retrieved chunk (retrieve) are redacted, and the
model itself is wrapped in GuardedLLM, which redacts every outgoing message as a final backstop.
"""
import json
import operator
import re
from collections import Counter
from typing import Annotated

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from typing_extensions import NotRequired, TypedDict

from common.generate import ABSTAIN, answer, text_of
from common.store import Index, rrf_merge
from demo5_agentic_rag.guardrails import GuardedLLM, describe, redact, redact_doc

MAX_REWRITES = 2


class State(TypedDict):
    question: str
    queries: NotRequired[list[str]]
    docs: NotRequired[list[dict]]
    relevant: NotRequired[list[dict]]
    route: NotRequired[str]
    rewrites: NotRequired[int]
    answer: NotRequired[str]
    trace: Annotated[list[str], operator.add]  # reducer: every node appends a line


ROUTER = ("Decide if the user message needs a search of the company documents (policies, benefits, runbooks, "
          "API docs, pricing, release notes, licences, patents). Reply with exactly SEARCH or CHAT (greetings, thanks, small talk).")
PLAN = ("Split the question into the smallest set of independent search queries (1 to 3) needed to answer it. "
        "Reply with ONLY a JSON list of strings. A simple question stays one query.")
GRADE = ("You grade search results. For the question, list which numbered passages contain information that helps "
         "answer it. Reply with ONLY JSON: {\"relevant\": [<numbers>]}. Use an empty list if none help.")
REWRITE = ("The previous search queries found nothing useful. Write one better search query for the question: use "
           "different keywords, synonyms or the formal names a company document would use. Reply with the query only.")
CHAT = "You are a friendly assistant for Helio Robotics employees. Reply briefly; mention you can search company documents."


def _json(text: str, opener: str, closer: str):
    m = re.search(re.escape(opener) + r".*" + re.escape(closer), text, re.S)
    try:
        return json.loads(m.group(0)) if m else None
    except json.JSONDecodeError:
        return None


def build_graph(llm, index: Index, k: int = 4):
    llm = GuardedLLM(llm)  # backstop: nothing reaches the model unredacted

    def guard(state: State):
        clean, counts = redact(state["question"])
        return {"question": clean, "trace": [f"guard -> {describe(counts)}"]}

    def router(state: State):
        verdict = text_of(llm.invoke([SystemMessage(content=ROUTER), HumanMessage(content=state["question"])]))
        route = "chat" if "CHAT" in verdict.upper() and "SEARCH" not in verdict.upper() else "search"
        return {"route": route, "trace": [f"router -> {route}"]}

    def route_after_router(state: State):
        return "direct" if state["route"] == "chat" else "plan"

    def direct(state: State):
        reply = text_of(llm.invoke([SystemMessage(content=CHAT), HumanMessage(content=state["question"])]))
        return {"answer": reply, "trace": ["direct reply (no retrieval)"]}

    def plan(state: State):
        parsed = _json(text_of(llm.invoke([SystemMessage(content=PLAN), HumanMessage(content=state["question"])])), "[", "]")
        queries = [q for q in parsed if isinstance(q, str) and q.strip()][:3] if isinstance(parsed, list) else []
        queries = queries or [state["question"]]
        return {"queries": queries, "rewrites": 0, "trace": [f"plan -> {queries}"]}

    def retrieve(state: State):
        docs = rrf_merge(*[index.search(q, "hybrid", k) for q in state["queries"]], k=k * len(state["queries"]))
        masked = Counter()
        clean_docs = []
        for d in docs:
            clean, counts = redact_doc(d)
            clean_docs.append(clean)
            masked += counts
        return {"docs": clean_docs, "trace": [f"retrieve -> {[d['id'] for d in docs]} ({describe(masked)})"]}

    def grade(state: State):
        docs = state["docs"]
        listing = "\n\n".join(f"[{i}] {d['text'][:500]}" for i, d in enumerate(docs, 1))
        reply = text_of(llm.invoke([SystemMessage(content=GRADE),
                                    HumanMessage(content=f"Question: {state['question']}\n\n{listing}")]))
        parsed = _json(reply, "{", "}") or {}
        keep = {int(n) for n in parsed.get("relevant", []) if str(n).isdigit() and 1 <= int(n) <= len(docs)}
        relevant = [d for i, d in enumerate(docs, 1) if i in keep]
        return {"relevant": relevant, "trace": [f"grade -> kept {[d['id'] for d in relevant]}"]}

    def after_grade(state: State):
        if state["relevant"]:
            return "generate"
        return "rewrite" if state["rewrites"] < MAX_REWRITES else "abstain"

    def rewrite(state: State):
        new_q = text_of(llm.invoke([SystemMessage(content=REWRITE),
                                    HumanMessage(content=f"Question: {state['question']}\nFailed queries: {state['queries']}")])).strip()
        return {"queries": [new_q], "rewrites": state["rewrites"] + 1, "trace": [f"rewrite -> {new_q!r}"]}

    def generate(state: State):
        return {"answer": answer(llm, state["question"], state["relevant"]), "trace": ["generate (grounded, cited)"]}

    def abstain(state: State):
        return {"answer": ABSTAIN, "trace": ["abstain (nothing relevant after retries)"]}

    g = StateGraph(State)
    for name, fn in [("guard", guard), ("router", router), ("direct", direct), ("plan", plan), ("retrieve", retrieve),
                     ("grade", grade), ("rewrite", rewrite), ("generate", generate), ("abstain", abstain)]:
        g.add_node(name, fn)
    g.add_edge(START, "guard")
    g.add_edge("guard", "router")
    g.add_conditional_edges("router", route_after_router, {"direct": "direct", "plan": "plan"})
    g.add_edge("plan", "retrieve")
    g.add_edge("retrieve", "grade")
    g.add_conditional_edges("grade", after_grade, {"generate": "generate", "rewrite": "rewrite", "abstain": "abstain"})
    g.add_edge("rewrite", "retrieve")
    for end in ("direct", "generate", "abstain"):
        g.add_edge(end, END)
    return g.compile()
