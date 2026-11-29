"""Demo 5 - Agentic RAG.   (needs OPENROUTER_API_KEY)

  python -m demo5_agentic_rag.run "How many requests per minute does Pro allow, and what does it cost?"
  python -m demo5_agentic_rag.run "What is the company policy on pets in the office?"     # watch it abstain
  python -m demo5_agentic_rag.run "hi there!"                                              # no retrieval at all

Data-leak guardrail (PII / secrets are masked before reaching the LLM):
  python -m demo5_agentic_rag.run "What are the IT helpdesk hours and how do I reach them?"   # chunks masked
  python -m demo5_agentic_rag.run "My email is jane.doe@gmail.com and my SSN is 123-45-6789. How many PTO days do I get?"
"""
import sys

from common.embed import get_embedder
from common.llm import get_llm
from common.store import Index
from demo5_agentic_rag.graph import build_graph


def main():
    q = " ".join(sys.argv[1:]) or "How many requests per minute does the Pro plan allow, and how much does it cost?"
    graph = build_graph(get_llm(), Index("structure", get_embedder()))
    print(f"Q: {q}\n")
    for update in graph.stream({"question": q, "trace": []}, stream_mode="updates"):
        for node, delta in update.items():
            for line in delta.get("trace", []):
                print(f"  [{node}] {line}")
            if "answer" in delta:
                print(f"\nA: {delta['answer']}")


if __name__ == "__main__":
    main()
