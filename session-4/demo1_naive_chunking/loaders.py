"""Turn an uploaded file (.md, .txt, .pdf) into a Doc the chunkers understand."""
import io
import re
from dataclasses import replace
from datetime import date
from pathlib import Path

from common.corpus import Doc, parse_markdown

SUPPORTED = ["md", "txt", "pdf"]


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    return "\n\n".join((page.extract_text() or "").strip() for page in reader.pages).strip()


def file_to_doc(name: str, data: bytes) -> Doc:
    path = Path(name)
    ext = path.suffix.lower().lstrip(".")
    if ext not in SUPPORTED:
        raise ValueError(f"Unsupported file type .{ext}; use one of {', '.join(SUPPORTED)}.")
    doc_id = "upload-" + (re.sub(r"[^a-z0-9]+", "-", path.stem.lower()).strip("-") or "file")

    if ext == "pdf":
        text = _pdf_text(data)
        if not text:
            raise ValueError(f"{name}: no text found (scanned PDFs need OCR first).")
        raw = text
    else:
        raw = data.decode("utf-8", errors="replace")

    doc = parse_markdown(doc_id, raw)  # front matter in an uploaded .md is honoured
    if not doc.text:
        raise ValueError(f"{name}: file is empty.")
    return replace(doc,
                   title=doc.title if doc.title != doc_id else name,
                   type=doc.type if doc.type != "docs" else "upload",
                   date=doc.date or date.today().isoformat())
