"""Four ways to cut a document into chunks. The choice changes what retrieval can find."""
import re
from dataclasses import dataclass

from common.corpus import Doc


@dataclass
class Chunk:
    doc_id: str
    n: int
    heading: str
    text: str

    @property
    def id(self) -> str:
        return f"{self.doc_id}#{self.n}"


def _mk(doc: Doc, pieces: list[tuple[str, str]]) -> list[Chunk]:
    return [Chunk(doc.id, i, h, t.strip()) for i, (h, t) in enumerate(pieces) if t.strip()]


def fixed(doc: Doc, size: int = 400, overlap: int = 0) -> list[Chunk]:
    """Blind character windows. Cheap, and happily cuts sentences and tables in half."""
    step = max(1, size - overlap)
    return _mk(doc, [("", doc.text[i : i + size]) for i in range(0, len(doc.text), step)])


def fixed_overlap(doc: Doc) -> list[Chunk]:
    return fixed(doc, size=400, overlap=100)


def recursive(doc: Doc, target: int = 500) -> list[Chunk]:
    """Split on paragraphs, then sentences, packing pieces up to ~target characters."""
    units: list[str] = []
    for para in re.split(r"\n\s*\n", doc.text):
        if len(para) <= target:
            units.append(para)
        else:
            units.extend(re.split(r"(?<=[.!?])\s+", para))
    pieces, cur = [], ""
    for u in units:
        if cur and len(cur) + len(u) > target:
            pieces.append(("", cur))
            cur = ""
        cur = f"{cur}\n\n{u}" if cur else u
    if cur:
        pieces.append(("", cur))
    return _mk(doc, pieces)


def structure(doc: Doc, max_chars: int = 1200) -> list[Chunk]:
    """Split on Markdown headings, keep tables whole, and prefix each chunk with its heading path
    and document title so a chunk still makes sense on its own."""
    sections: list[tuple[list[str], list[str]]] = []  # (heading path, lines)
    path: list[str] = []
    lines: list[str] = []
    for line in doc.text.splitlines():
        m = re.match(r"^(#{1,4})\s+(.*)", line)
        if m:
            if lines:
                sections.append((list(path), lines))
            level = len(m.group(1))
            path = path[: level - 1] + [m.group(2).strip()]
            lines = []
        else:
            lines.append(line)
    if lines:
        sections.append((list(path), lines))

    pieces = []
    for heading_path, sec_lines in sections:
        body = "\n".join(sec_lines).strip()
        if not body:
            continue
        heading = " > ".join(heading_path)
        # tables / lists stay in one chunk; only very long prose is split on blank lines
        parts = [body] if len(body) <= max_chars else [p for p in re.split(r"\n\s*\n", body) if p.strip()]
        for p in parts:
            pieces.append((heading, f"[{doc.title} | {heading}]\n{p}"))
    return _mk(doc, pieces)


CHUNKERS = {"fixed": fixed, "fixed_overlap": fixed_overlap, "recursive": recursive, "structure": structure}
