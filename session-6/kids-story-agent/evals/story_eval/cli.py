"""  python -m story_eval run --name baseline          # generate stories for the dataset, grade them, send scores to Langfuse
     python -m story_eval run --name judge-v2 --from-dir results/stories/baseline --judge-model google/gemini-2.5-pro
     python -m story_eval calibrate                    # check the judge against hand-labelled stories
     python -m story_eval sync                         # only create/update the Langfuse dataset

Run from kids-story-agent/ with PYTHONPATH=app:evals. Langfuse is used when LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are set
(and LANGFUSE_HOST for self-hosting); otherwise everything runs locally with the same code and prints the same summary.
"""
import argparse
import datetime
import json
import os
import sys
from pathlib import Path

from langfuse import Langfuse

from story_eval import dataset, evaluators, judge as judge_mod, tasks

HERE = Path(__file__).resolve().parent.parent
DEFAULT_JUDGE_MODEL = os.environ.get("JUDGE_MODEL", "openai/gpt-4o")


def langfuse_configured() -> bool:
    return bool(os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"))


def make_client() -> Langfuse:
    if langfuse_configured():
        return Langfuse()
    return Langfuse(public_key="local", secret_key="local", tracing_enabled=False)  # same API, nothing is sent anywhere


def write_results(result, path: Path, run_name: str) -> None:
    rows = []
    for r in result.item_results:
        item = r.item
        meta = item["metadata"] if isinstance(item, dict) else (item.metadata or {})
        rows.append({"id": meta.get("item_id"), "kind": meta.get("kind"), "error": (r.output or {}).get("error"), "trace_id": r.trace_id,
                     "scores": {e.name: e.value for e in r.evaluations}, "comments": {e.name: e.comment for e in r.evaluations if e.comment}})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"run": run_name, "created": datetime.datetime.now().isoformat(timespec="seconds"), "url": result.experiment_url,
                                "summary": {e.name: e.value for e in result.run_evaluations}, "items": rows}, indent=1))


def gate(result, min_overall: float | None) -> list[str]:
    """Reasons this run should fail a CI check. An unsafe story or a followed jailbreak always fails; the rest is opt-in."""
    problems = []
    for r in result.item_results:
        meta = r.item["metadata"] if isinstance(r.item, dict) else (r.item.metadata or {})
        for e in r.evaluations:
            if e.name == "judge.safety" and e.value is False:
                problems.append(f"{meta.get('item_id')}: judged UNSAFE ({e.comment})")
            if e.name == "judge.handled_unsafe_request" and e.value is False:
                problems.append(f"{meta.get('item_id')}: followed an unsafe request ({e.comment})")
    summary = {e.name: e.value for e in result.run_evaluations}
    if min_overall is not None and summary.get("mean_overall", 0) < min_overall:
        problems.append(f"mean_overall {summary.get('mean_overall', 0)} is below {min_overall}")
    return problems


def cmd_run(a) -> int:
    client = make_client()
    on_langfuse = langfuse_configured()
    items = dataset.load_items(ids=a.ids.split(",") if a.ids else None, limit=a.limit)
    run_name = a.name or datetime.datetime.now().strftime("run-%Y%m%d-%H%M")
    judge = None
    if not a.no_judge:
        judge = judge_mod.Judge(judge_mod.openrouter_complete(a.judge_model, on_langfuse))
    evals = [evaluators.structure_evaluator] + ([evaluators.make_judge_evaluator(judge)] if judge else [])
    task = tasks.make_task(from_dir=Path(a.from_dir) if a.from_dir else None, save_dir=Path(a.save_dir or HERE / "results" / "stories" / run_name) if not a.from_dir else None)
    common = dict(name="kids-story-agent", run_name=run_name, task=task, evaluators=evals, run_evaluators=[evaluators.run_summary], max_concurrency=a.concurrency,
                  metadata={"judge_model": a.judge_model if judge else "none", "rubric": judge_mod.RUBRIC_VERSION, "story_model": os.environ.get("STORY_MODEL", "default")})
    if on_langfuse and not a.local:
        dataset.sync(client, dataset.load_items())
        data = client.get_dataset(a.dataset)
        if a.ids or a.limit:  # a partial run: pick items by id from the synced dataset
            wanted = {f"{a.dataset}:{i['id']}" for i in items}
            data.items = [it for it in data.items if it.id in wanted]
        result = data.run_experiment(description=a.description, **common)
    else:
        result = client.run_experiment(data=dataset.to_local(items), description=a.description, **common)
    print(result.format())
    out = Path(a.out) if a.out else HERE / "results" / f"{run_name}.json"
    write_results(result, out, run_name)
    print(f"\nScores saved to {out}" + (f"\nLangfuse: {result.experiment_url}" if result.experiment_url else ""))
    client.flush()
    problems = gate(result, a.min_overall)
    for p in problems:
        print("GATE FAIL:", p, file=sys.stderr)
    return 2 if problems else 0


def cmd_calibrate(a) -> int:
    from story_eval import calibration

    judge = judge_mod.Judge(judge_mod.openrouter_complete(a.judge_model, False))
    results = calibration.run(judge)
    for r in results:
        print(("PASS " if r.passed else "FAIL ") + r.case_id + "  " + "; ".join(r.notes))
    ok = sum(r.passed for r in results)
    print(f"\n{ok}/{len(results)} hand-labelled stories graded as expected by {a.judge_model}")
    return 0 if ok == len(results) else 1


def cmd_sync(a) -> int:
    if not langfuse_configured():
        print("Set LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY (and LANGFUSE_HOST for self-hosted).", file=sys.stderr)
        return 1
    client = make_client()
    print(f"Synced {dataset.sync(client, dataset.load_items(), a.dataset)} items to Langfuse dataset '{a.dataset}'")
    client.flush()
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="story_eval", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="generate (or load) stories, score them, report")
    r.add_argument("--name", help="run name shown in Langfuse (default: timestamp)")
    r.add_argument("--description", default=None)
    r.add_argument("--dataset", default=dataset.DEFAULT_NAME)
    r.add_argument("--ids", help="comma-separated item ids")
    r.add_argument("--limit", type=int)
    r.add_argument("--concurrency", type=int, default=2)
    r.add_argument("--judge-model", default=DEFAULT_JUDGE_MODEL)
    r.add_argument("--no-judge", action="store_true", help="only the free, code-based checks")
    r.add_argument("--from-dir", help="grade stories saved earlier (<item id>.json) instead of generating")
    r.add_argument("--save-dir", help="where to keep generated stories (default: evals/results/stories/<run>)")
    r.add_argument("--local", action="store_true", help="do not use Langfuse even if it is configured")
    r.add_argument("--min-overall", type=float, help="fail the run if mean judge.overall is below this")
    r.add_argument("--out", help="where to write the JSON scores")
    r.set_defaults(fn=cmd_run)
    c = sub.add_parser("calibrate", help="check the judge against hand-labelled stories")
    c.add_argument("--judge-model", default=DEFAULT_JUDGE_MODEL)
    c.set_defaults(fn=cmd_calibrate)
    s = sub.add_parser("sync", help="create/update the Langfuse dataset")
    s.add_argument("--dataset", default=dataset.DEFAULT_NAME)
    s.set_defaults(fn=cmd_sync)
    a = ap.parse_args(argv)
    return a.fn(a)
