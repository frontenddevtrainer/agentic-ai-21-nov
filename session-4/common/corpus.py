"""Load the demo corpus (corpus/**/*.md with a tiny front-matter block)."""
from dataclasses import dataclass
from pathlib import Path

CORPUS_DIR = Path(__file__).resolve().parent.parent / "corpus"


@dataclass
class Doc:
    id: str       # file name without extension, e.g. "pto-policy-2025"
    title: str
    type: str     # policy | handbook | runbook | docs | misc
    version: str
    date: str
    status: str   # current | superseded
    text: str     # body without the front matter


def load_docs(root: Path = CORPUS_DIR) -> list[Doc]:
    docs = []
    for path in sorted(root.rglob("*.md")):
        raw = path.read_text()
        meta: dict[str, str] = {}
        body = raw
        if raw.startswith("---\n"):
            head, _, body = raw[4:].partition("\n---\n")
            for line in head.splitlines():
                k, _, v = line.partition(":")
                meta[k.strip()] = v.strip()
        docs.append(Doc(path.stem, meta.get("title", path.stem), meta.get("type", "docs"),
                        meta.get("version", ""), meta.get("date", ""), meta.get("status", "current"),
                        body.strip()))
    return docs
