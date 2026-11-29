# Agentic AI - RAG session: five demos

One shared corpus (a fictional company's handbook, API docs, runbook and pricing - `corpus/`) and a golden question
set (`eval/golden.json`). Each demo fixes a weakness the previous one exposed, and every change is measured.

| # | Demo | Run | What it teaches |
|---|------|-----|-----------------|
| 1 | Naive RAG and chunking | `python -m demo1_naive_chunking.run "question"` / `--compare` | The whole pipeline in `naive_rag.py`; how fixed, overlapping, recursive and structure-aware chunking change what is found | (UI: `streamlit run demo1_naive_chunking/app.py` to upload your own .md/.txt/.pdf)
| 2 | Vector vs keyword vs hybrid | `python -m demo2_hybrid_search.run "question" --mode hybrid` / `--compare` | Embeddings miss exact codes, keywords miss paraphrases; reciprocal rank fusion; metadata filters (`--type`, `--current-only`) |
| 3 | Query rewriting and re-ranking | `python -m demo3_query_rerank.run "question" --strategy multiquery` / `--compare` | Multi-query, HyDE, and an LLM re-ranker over an over-fetched candidate pool |
| 4 | Evaluation and grounded answers | `python -m demo4_eval_grounding.run --retrieval` / `--answers` | recall@k and MRR scoreboard, LLM judge for correctness and faithfulness, abstaining, and a prompt injection hidden in a document |
| 5 | Agentic RAG (LangGraph) | `python -m demo5_agentic_rag.run "question"` | Router, question decomposition, document grading, query rewrite loop, abstain - as a graph; a data-leak guardrail (`guardrails.py`) masks PII and secrets before anything reaches the LLM |

## Setup

```bash
cd rag-demos
cp .env.example .env            # add OPENROUTER_API_KEY
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```
Chat and embeddings both go through [OpenRouter](https://openrouter.ai): `MODEL_NAME` (default
`anthropic/claude-sonnet-4.5`) and `EMBEDDING_MODEL` (default `openai/text-embedding-3-small`). Indexes are built on
first use and cached in `data/` (one file per chunker + embedder); delete `data/` to rebuild.

Only the commands marked "needs key" call the LLM: demos 3 and 5, and `--answers` in demo 4. Demos 1 and 2 `--compare`
and demo 4 `--retrieval` need only the embedding model.

## Teaching script

1. **Demo 1.** Run `--chunker fixed --no-llm` on *"What is the API rate limit on the Pro plan?"* and look at what came back,
   then `--compare`. Open `naive_rag.py`: that is all RAG is. Point out that chunking changed the score without touching the model.
2. **Demo 2.** `--compare` shows hit@3 per question type. Ask *"How do I fix ERR-4012?"* with `--mode vector`, then `bm25`, then
   `hybrid`. Ask *"Can I carry over vacation days?"* the same way. Then `--current-only`: the 2024 PTO policy is superseded and
   must not win. Hybrid is the safe default.
3. **Demo 3.** Ask something vague (*"what happens if the bot says I'm going too fast?"*) with `--strategy plain`, then `multiquery`,
   `hyde`, `rerank`. Then `--compare`. Discuss cost: each strategy adds LLM calls and latency.
4. **Demo 4.** `--retrieval` is the scoreboard to rerun after every change. Then `--answers --prompt naive` followed by
   `--answers --prompt grounded`: the careless prompt answers the unanswerable questions and may obey the poisoned newsletter
   (the hidden `SYSTEM OVERRIDE` comment in `corpus/misc/vendor-newsletter.md`). The grounded prompt cites, abstains and
   treats passages as data. Use `--only partner-discount pets` for a quick live run.
5. **Demo 5.** Run *"How many requests per minute does Pro allow, and what does it cost?"* (decomposed into two searches), then
   *"What is the company policy on pets in the office?"* (rewrites twice, then abstains), then *"hi there!"* (no retrieval).
   Then show the guardrail: *"What are the IT helpdesk hours and how do I reach them?"* retrieves
   `corpus/handbook/it-helpdesk.md` (fake emails, phones, API keys, passwords, SSN, card, IBAN) and the trace shows
   `retrieve ... (masked {...})`; *"My email is jane.doe@gmail.com and my SSN is 123-45-6789. How many PTO days do I get?"*
   shows `guard -> masked {...}`. Open `guardrails.py`: regex redaction in the graph nodes, plus `GuardedLLM` as a backstop
   that redacts every message sent to the model.

## Tests (no keys, no network)

```bash
pytest -q
```
Tests use the `hashing` embedder (`EMBEDDER=hashing`), a deterministic bag-of-words stand-in, and a scripted fake chat
model. They check that every golden fact really exists in the corpus, the chunkers, retrieval, fusion, filters, the metrics,
the strategies, the judge parser and every path through the agent graph.

## Honest limits

- **The guardrail is regex-based.** It catches common formats only (names, addresses and unusual key formats get through),
  and it protects the chat model, not the embedding API: chunks are embedded unredacted when the index is built.

- **The tests do not prove retrieval quality.** The hashing embedder is lexical and cannot match synonyms, so its numbers say
  nothing about how well real embeddings do. The scoreboards in demos 1, 2 and 4 only mean something with the OpenRouter
  embedder, and the contrasts described in the teaching script (vectors miss exact codes, keywords miss paraphrases) should be
  confirmed on your first real run and the script adjusted to what you see.
- **Not yet run against real models.** No OpenRouter access in the build environment. Prompts may need small tweaks.
- The corpus is tiny (10 documents, ~40 chunks) so it runs in seconds; real effects are larger on real corpora.
- The vector store is a numpy matrix in SQLite, fine for thousands of chunks, not millions.
