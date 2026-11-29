"""Demo 3 - Query rewriting and re-ranking.   (needs OPENROUTER_API_KEY)

  python -m demo3_query_rerank.run "what do I do if the bot says I'm going too fast?" --strategy multiquery
  python -m demo3_query_rerank.run --compare       # recall@3 / MRR for every strategy on the golden set
"""
import argparse

from common.embed import get_embedder
from common.evalkit import evaluate_retrieval
from common.llm import get_llm
from common.store import Index
from demo3_query_rerank.strategies import STRATEGIES

K = 3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="*")
    ap.add_argument("--strategy", choices=list(STRATEGIES), default="multiquery")
    ap.add_argument("--chunker", default="structure")
    ap.add_argument("--compare", action="store_true")
    a = ap.parse_args()
    ix, llm = Index(a.chunker, get_embedder()), get_llm()

    if a.compare:
        print(f"embedder: {ix.embedder.name}   chunker: {ix.chunker}   (~{len(STRATEGIES)} x 18 questions of LLM calls)\n")
        print(f"{'strategy':<12}{'recall@3':>9}{'MRR':>7}")
        for name, fn in STRATEGIES.items():
            r = evaluate_retrieval(lambda q, fn=fn: fn(llm, ix, q, 10))
            print(f"{name:<12}{r['recall@3']:>9.2f}{r['mrr']:>7.2f}")
        return

    q = " ".join(a.question) or "what do I do if the bot says I'm going too fast?"
    hits = STRATEGIES[a.strategy](llm, ix, q, K)
    print(f"Q: {q}\nstrategy={a.strategy}\n")
    for h in hits:
        print(f"  #{h['rank']} {h['score']:.3f}  {h['id']}  {h['text'].replace(chr(10), ' ')[:200]}")


if __name__ == "__main__":
    main()
