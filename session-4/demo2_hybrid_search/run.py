"""Demo 2 - Vector search vs keyword search vs hybrid.

  python -m demo2_hybrid_search.run "How do I fix ERR-4012?" --mode bm25
  python -m demo2_hybrid_search.run "Can I carry over vacation?" --mode vector --current-only
  python -m demo2_hybrid_search.run --compare          # hit@3 by question type for each mode (no LLM)
"""
import argparse
from collections import defaultdict

from common.embed import get_embedder
from common.evalkit import evaluate_retrieval
from common.store import Index

MODES = ["vector", "bm25", "hybrid"]


def compare(ix: Index):
    results = {m: evaluate_retrieval(lambda q, m=m: ix.search(q, m, 10)) for m in MODES}
    by_kind: dict[str, dict[str, list[bool]]] = defaultdict(lambda: defaultdict(list))
    for m, r in results.items():
        for row in r["rows"]:
            by_kind[row["kind"]][m].append(bool(row["rank"] and row["rank"] <= 3))
    print(f"embedder: {ix.embedder.name}   chunker: {ix.chunker}   (hit@3 = needed fact in top 3 chunks)\n")
    print(f"{'question type':<18}{'n':>3}" + "".join(f"{m:>9}" for m in MODES))
    for kind, per in sorted(by_kind.items()):
        n = len(per["vector"])
        print(f"{kind:<18}{n:>3}" + "".join(f"{sum(per[m]) / n:>9.2f}" for m in MODES))
    print(f"{'ALL':<18}{results['vector']['n']:>3}" + "".join(f"{results[m]['recall@3']:>9.2f}" for m in MODES))
    print(f"{'MRR':<21}" + "".join(f"{results[m]['mrr']:>9.2f}" for m in MODES))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="*")
    ap.add_argument("--mode", choices=MODES, default="hybrid")
    ap.add_argument("--k", type=int, default=4)
    ap.add_argument("--type", help="metadata filter: policy | handbook | runbook | docs | misc")
    ap.add_argument("--current-only", action="store_true", help="metadata filter: drop superseded documents")
    ap.add_argument("--chunker", default="structure")
    ap.add_argument("--compare", action="store_true")
    ap.add_argument("--answer", action="store_true", help="also generate a grounded answer (needs OPENROUTER_API_KEY)")
    a = ap.parse_args()
    ix = Index(a.chunker, get_embedder())
    if a.compare:
        return compare(ix)
    q = " ".join(a.question) or "How do I fix ERR-4012?"
    flt = {"type": a.type, "current_only": a.current_only}
    hits = ix.search(q, a.mode, a.k, flt)
    print(f"Q: {q}\nmode={a.mode}  filter={ {k: v for k, v in flt.items() if v} or 'none'}\n")
    for h in hits:
        body = h["text"].replace("\n", " ")
        print(f"  #{h['rank']} {h['score']:.3f}  {h['id']} [{h['status']}]  {body[:200]}")
    if a.answer:
        from common.generate import answer
        from common.llm import get_llm

        print("\nA:", answer(get_llm(), q, hits))


if __name__ == "__main__":
    main()
