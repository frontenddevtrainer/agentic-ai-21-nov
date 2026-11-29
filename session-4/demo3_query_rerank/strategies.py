"""Retrieval strategies that improve on 'embed the question and take top-k'."""
import json
import re

from langchain_core.messages import HumanMessage, SystemMessage

from common.generate import text_of
from common.store import Index, rrf_merge

POOL = 10  # candidates fetched before any re-ranking

MULTI_QUERY = (
    "Rewrite the user's question as 3 different search queries that could find the answer in a company "
    "handbook, API docs or runbook. Use different wording and likely keywords. One query per line, no numbering."
)
HYDE = (
    "Write a short passage (2-3 sentences) in the style of an internal company document that would contain "
    "the answer to the question. Invent plausible specifics; it will only be used for searching, never shown."
)
RERANK = (
    "You rank search results. For the question, give each numbered passage a relevance score from 0 (irrelevant) "
    "to 10 (contains the exact answer). Reply with ONLY JSON: {\"scores\": [<one number per passage, in order>]}."
)


def plain(llm, ix: Index, q: str, k: int) -> list[dict]:
    return ix.search(q, "hybrid", k)


def multi_query(llm, ix: Index, q: str, k: int, n: int = 3) -> list[dict]:
    """Ask the model for several phrasings, search each, and fuse the rankings."""
    lines = text_of(llm.invoke([SystemMessage(content=MULTI_QUERY), HumanMessage(content=q)])).splitlines()
    queries = [q] + [re.sub(r"^[\-\d\.\)\s]+", "", ln).strip() for ln in lines if ln.strip()][:n]
    return rrf_merge(*[ix.search(x, "hybrid", POOL) for x in queries], k=k)


def hyde(llm, ix: Index, q: str, k: int) -> list[dict]:
    """HyDE: search with a made-up ANSWER, which often looks more like the real passage than the question
    does (its wording and keywords match the document). The question is kept so the intent isn't lost."""
    fake_doc = text_of(llm.invoke([SystemMessage(content=HYDE), HumanMessage(content=q)]))
    return ix.search(f"{q}\n{fake_doc}", "hybrid", k)


def rerank(llm, ix: Index, q: str, k: int) -> list[dict]:
    """Over-fetch, then let the model re-order the candidates by how directly they answer the question."""
    cands = ix.search(q, "hybrid", POOL)
    listing = "\n\n".join(f"[{i}] {c['text'][:600]}" for i, c in enumerate(cands, 1))
    reply = text_of(llm.invoke([SystemMessage(content=RERANK), HumanMessage(content=f"Question: {q}\n\n{listing}")]))
    m = re.search(r"\{.*\}", reply, re.S)
    try:
        scores = [float(s) for s in json.loads(m.group(0))["scores"]] if m else []
    except (json.JSONDecodeError, KeyError, ValueError, TypeError):
        scores = []
    if len(scores) != len(cands):  # bad reply: keep the original order rather than guess
        return cands[:k]
    order = sorted(range(len(cands)), key=lambda i: (-scores[i], i))
    return [{**cands[i], "rank": r, "score": scores[i]} for r, i in enumerate(order[:k], 1)]


STRATEGIES = {"plain": plain, "multiquery": multi_query, "hyde": hyde, "rerank": rerank}
