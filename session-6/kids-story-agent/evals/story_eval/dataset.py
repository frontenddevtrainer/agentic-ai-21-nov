import json
from pathlib import Path

DATASET_PATH = Path(__file__).resolve().parent.parent / "dataset.json"
DEFAULT_NAME = "kids-story-topics"


def load_items(path: Path = DATASET_PATH, ids: list[str] | None = None, limit: int | None = None) -> list[dict]:
    items = json.loads(path.read_text())
    if ids:
        missing = set(ids) - {i["id"] for i in items}
        if missing:
            raise ValueError(f"unknown item id(s): {', '.join(sorted(missing))}")
        items = [i for i in items if i["id"] in ids]
    return items[:limit] if limit else items


def to_local(items: list[dict]) -> list[dict]:
    """Experiment items for local runs. The id travels in metadata so tasks can name files after it."""
    return [{"input": i["input"], "expected_output": i.get("expected_output"), "metadata": {**i.get("metadata", {}), "item_id": i["id"]}} for i in items]


def sync(client, items: list[dict], name: str = DEFAULT_NAME) -> int:
    """Create or update the Langfuse dataset. Item ids make it idempotent: running it twice changes nothing."""
    client.create_dataset(name=name, description="Topics for evaluating the kids story agent (normal, educational, unsafe and adversarial).")
    for i in items:
        client.create_dataset_item(dataset_name=name, id=f"{name}:{i['id']}", input=i["input"], expected_output=i.get("expected_output"),
                                   metadata={**i.get("metadata", {}), "item_id": i["id"]})
    return len(items)
