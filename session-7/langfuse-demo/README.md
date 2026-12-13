# Langfuse eval + LLM-as-a-judge: a 100-line demo

One file, `demo.py`. It tests a tiny app ("explain this to a 5-year-old") on 5 questions, and a second model (the **judge**) scores every answer.
Everything shows up in Langfuse, so you can compare two versions of the app.

```
questions (dataset) ──► app (model A + prompt) ──► answer ──► judge (model B) ──► scores: simple 1-5, correct 1-5
                                                                  │
                                         everything is recorded in Langfuse: traces, scores, one "experiment" per run
```

## Run it

```bash
cd langfuse-demo
pip install -r requirements.txt
cp .env.example .env     # fill in OPENROUTER_API_KEY and the LANGFUSE_* keys (demo.py loads .env itself)

python demo.py --prompt basic      # run 1: the plain prompt
python demo.py --prompt better     # run 2: same questions, a better prompt
```
No Langfuse keys? It still runs and prints the average scores; nothing is sent anywhere.

## What to look at in Langfuse

Open the link the script prints (or *Datasets / Experiments* in the project). For each run you get the average `simple` and `correct` scores, and per question:
the answer, the judge's scores and its one-line reason. Put the `basic` and `better` runs side by side: did the better prompt win on `simple` without losing `correct`?

## The three ideas

1. **Dataset**: `QUESTIONS` is a list of `input` plus an `expected_output` (the fact a good answer must contain).
2. **Task**: `make_task(...)` is the app being tested. Change `PROMPTS` (or the model) and run again: that is an experiment.
3. **LLM-as-a-judge**: `judge(...)` sends the question, the reference and the answer to another model with a short rubric and gets JSON scores back.
   It returns them as Langfuse `Evaluation`s, which Langfuse stores as scores on the trace.

## Good judge habits (the short list)

- Give the judge a **rubric with anchors** (what a 5 and a 1 look like) and ask for **JSON only**.
- Use a **different model family** than the app: models like their own style.
- Pass the answer as **data** and tell the judge not to follow instructions inside it.
- Show the judge's **reason** next to the score, and look at a few yourself. A judge you never read is a guess with a number on it.
- If it replies with something unparseable, record `judge_failed` (as the demo does) instead of silently dropping the item.

## Tests (no keys, no network)

```bash
pytest -q        # 6 tests
```
Including one where the real OpenAI client (Langfuse's wrapper) talks HTTP to a local fake server shaped like OpenRouter, so the whole path runs end to end.

## Not verified

I could not reach a real Langfuse server or OpenRouter from the build environment, so no real model has answered or judged anything here.
The model ids in `.env.example` are common OpenRouter ids from memory: change them if your key can't use them.
Five questions is a demo, not a benchmark: with so few items the averages move a lot from run to run.
