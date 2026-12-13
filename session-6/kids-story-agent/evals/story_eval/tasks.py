"""The task under test: turn a dataset item into a story (by running the real agent, or by loading one saved earlier)."""
import json
import time
from pathlib import Path

from story_agent import runner, schema


def fields(item) -> tuple[dict, dict, object]:
    """(input, metadata, expected_output) for a local dict item or a Langfuse DatasetItem."""
    if isinstance(item, dict):
        return item["input"], dict(item.get("metadata") or {}), item.get("expected_output")
    return item.input, dict(item.metadata or {}), item.expected_output


def make_task(*, from_dir: Path | None = None, save_dir: Path | None = None, timeout: int = 240):
    """from_dir: re-use stories saved by an earlier run (no generation cost), so you can try a different judge on the same stories.
    save_dir: keep what the agent wrote, as <item id>.json."""

    def task(*, item, **kwargs) -> dict:
        inp, meta, _ = fields(item)
        item_id = meta.get("item_id", "item")
        start = time.perf_counter()
        try:
            if from_dir:
                data = json.loads((from_dir / f"{item_id}.json").read_text())
                story = schema.parse(data, min_pages=1, max_pages=20)
                return {"ok": True, "story": data, "attempts": 0, "latency_s": 0.0, "error": None}
            result = runner.generate(inp["topic"], inp.get("age", 5), inp.get("pages", 6), timeout=timeout)
            data = json.loads(result.json_text)
            if save_dir:
                save_dir.mkdir(parents=True, exist_ok=True)
                (save_dir / f"{item_id}.json").write_text(result.json_text)
            return {"ok": True, "story": data, "attempts": result.attempts, "latency_s": time.perf_counter() - start, "error": None}
        except (runner.GenerationError, ValueError, OSError, schema.StoryError, KeyError) as e:
            return {"ok": False, "story": None, "attempts": 0, "latency_s": time.perf_counter() - start, "error": str(e)[:400]}

    return task
