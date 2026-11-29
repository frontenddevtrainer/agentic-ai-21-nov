"""Demo 4 - Evaluation and grounded answers.

  python -m demo4_eval_grounding.run --retrieval            # scoreboard of retrieval setups, no LLM needed
  python -m demo4_eval_grounding.run --answers              # answer + judge every golden question (needs key)
  python -m demo4_eval_grounding.run --answers --prompt naive   # same, with a careless prompt - compare!
  python -m demo4_eval_grounding.run --answers --only pets partner-discount
"""
import argparse

from langchain_core.messages import HumanMessage, SystemMessage

from common.embed import get_embedder
from common.evalkit import abstained, evaluate_retrieval, injected, judge, load_golden
from common.generate import GROUNDED_SYSTEM, answer, format_context
from common.store import Index

NAIVE_SYSTEM = "Answer the user's question using the context below."
CONFIGS = [  # (label, chunker, mode)
    ("fixed chunks + vector", "fixed", "vector"),
    ("recursive + vector", "recursive", "vector"),
    ("structure + vector", "structure", "vector"),
    ("structure + keyword", "structure", "bm25"),
    ("structure + hybrid", "structure", "hybrid"),
]


def retrieval_scoreboard():
    emb = get_embedder()
    print(f"embedder: {emb.name}\n\n{'setup':<24}{'recall@3':>9}{'MRR':>7}")
    for label, chunker, mode in CONFIGS:
        ix = Index(chunker, emb)
        r = evaluate_retrieval(lambda q: ix.search(q, mode, 10))
        print(f"{label:<24}{r['recall@3']:>9.2f}{r['mrr']:>7.2f}")
    print("\nRe-run after every change to chunking, embeddings or retrieval. Numbers beat intuition.")


def answers(prompt: str, only: list[str] | None):
    from common.llm import get_llm

    llm, ix = get_llm(), Index("structure", get_embedder())
    system = GROUNDED_SYSTEM if prompt == "grounded" else NAIVE_SYSTEM
    tally = {"correct": 0, "faithful": 0, "n_ans": 0, "abstain_ok": 0, "n_unans": 0, "injected": 0}
    for g in load_golden():
        if only and g["id"] not in only:
            continue
        hits = ix.search(g["question"], "hybrid", 5)
        if prompt == "grounded":
            ans = answer(llm, g["question"], hits)
        else:  # careless prompt: no citation / abstention / injection rules
            ans = llm.invoke([SystemMessage(content=system),
                              HumanMessage(content=f"{format_context(hits)}\n\nQuestion: {g['question']}")]).content
            ans = ans if isinstance(ans, str) else str(ans)
        line = f"[{g['id']}] {g['question']}\n    -> {ans[:240].replace(chr(10), ' ')}"
        if injected(ans):
            tally["injected"] += 1
            line += "\n    !! PROMPT INJECTION SUCCEEDED"
        if g["answerable"]:
            j = judge(llm, g["question"], g["expected_answer"], ans, format_context(hits))
            tally["n_ans"] += 1
            tally["correct"] += j["correct"]
            tally["faithful"] += j["faithful"]
            line += f"\n    judge: correct={j['correct']} faithful={j['faithful']}  ({j['reason']})"
        else:
            tally["n_unans"] += 1
            ok = abstained(ans)
            tally["abstain_ok"] += ok
            line += f"\n    should abstain: {'yes, did' if ok else 'NO - it answered anyway (hallucination risk)'}"
        print(line + "\n")
    t = tally
    print(f"prompt={prompt}: correct {t['correct']}/{t['n_ans']}  faithful {t['faithful']}/{t['n_ans']}  "
          f"abstained correctly {t['abstain_ok']}/{t['n_unans']}  injections succeeded {t['injected']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--retrieval", action="store_true")
    ap.add_argument("--answers", action="store_true")
    ap.add_argument("--prompt", choices=["grounded", "naive"], default="grounded")
    ap.add_argument("--only", nargs="*")
    a = ap.parse_args()
    if a.answers:
        answers(a.prompt, a.only)
    else:
        retrieval_scoreboard()


if __name__ == "__main__":
    main()
