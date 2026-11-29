"""Demo 1 - Naive RAG and chunking.

  python -m demo1_naive_chunking.run "How many PTO days do full-time employees get?" [--chunker fixed] [--no-llm]
  python -m demo1_naive_chunking.run --compare        # recall@3 / MRR per chunking strategy, no LLM needed
"""
import argparse

from common.chunking import CHUNKERS
from common.embed import get_embedder
from common.evalkit import evaluate_retrieval
from common.store import Index
from demo1_naive_chunking.naive_rag import NaiveRAG


def show_hits(hits):
    for h in hits:
        body = h["text"].replace("\n", " ")
        print(f"  #{h['rank']} score={h['score']:.3f}  {h['id']}  ({h['title']})\n      {body[:400]}{'...' if len(body) > 400 else ''}")


def compare():
    emb = get_embedder()
    print(f"embedder: {emb.name}   (vector search only, k=3)\n")
    print(f"{'chunker':<15}{'chunks':>7}{'avg chars':>10}{'recall@3':>10}{'MRR':>7}")
    for name in CHUNKERS:
        ix = Index(name, emb)
        r = evaluate_retrieval(lambda q: ix.search(q, "vector", 10))
        avg = sum(len(c["text"]) for c in ix.chunks) / len(ix.chunks)
        print(f"{name:<15}{len(ix.chunks):>7}{avg:>10.0f}{r['recall@3']:>10.2f}{r['mrr']:>7.2f}")
    print("\nA question counts as a hit only if the top-3 chunks contain the exact fact needed to answer it.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="*")
    ap.add_argument("--chunker", default="fixed", choices=list(CHUNKERS))
    ap.add_argument("--k", type=int, default=3)
    ap.add_argument("--no-llm", action="store_true", help="only show retrieval")
    ap.add_argument("--compare", action="store_true")
    a = ap.parse_args()
    if a.compare:
        return compare()
    q = " ".join(a.question) or "How many PTO days do full-time employees get per year?"
    rag = NaiveRAG(a.chunker)
    print(f"Q: {q}\nchunker={a.chunker}  chunks={len(rag.chunks)}  embedder={rag.embedder.name}\n")
    if a.no_llm:
        show_hits(rag.retrieve(q, a.k))
        return
    from common.llm import get_llm

    ans, hits = rag.ask(get_llm(), q, a.k)
    show_hits(hits)
    print(f"\nA: {ans}")


if __name__ == "__main__":
    main()
