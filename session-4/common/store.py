"""A small SQLite-backed index: chunks + embeddings (numpy) + FTS5 keyword index.

One index file per (chunker, embedder) pair is built on first use and cached in data/.
"""
import os
import re
import sqlite3
from pathlib import Path

import numpy as np

from common.chunking import CHUNKERS
from common.corpus import load_docs

ROOT = Path(__file__).resolve().parent.parent
RRF_K = 60  # standard reciprocal-rank-fusion constant


def data_dir() -> Path:
    d = Path(os.environ.get("RAG_DATA_DIR", ROOT / "data"))
    d.mkdir(parents=True, exist_ok=True)
    return d


STOPWORDS = set("a an and are as at be by can do does for from how i if in is it me my of on or the to we what when "
                "where which who why will with you your".split())


def _fts_query(text: str) -> str:
    """OR the meaningful words together; stopwords like 'how' and 'do' would match half the corpus."""
    words = [w for w in re.findall(r"[A-Za-z0-9]+", text.lower()) if w not in STOPWORDS]
    return " OR ".join(f'"{w}"' for w in words)


class Index:
    def __init__(self, chunker: str, embedder):
        self.chunker, self.embedder = chunker, embedder
        self.path = data_dir() / f"idx-{chunker}-{embedder.name}.db"
        if not self.path.exists():
            self._build()
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.chunks = [dict(r) for r in self.db.execute("SELECT * FROM chunks ORDER BY idx")]
        blob = self.db.execute("SELECT dim, data FROM vectors").fetchone()
        self.matrix = np.frombuffer(blob["data"], dtype=np.float32).reshape(-1, blob["dim"])

    # ---- build --------------------------------------------------------------
    def _build(self) -> None:
        docs = {d.id: d for d in load_docs()}
        chunks = [c for d in docs.values() for c in CHUNKERS[self.chunker](d)]
        vectors = self.embedder.embed_documents([c.text for c in chunks]).astype(np.float32)
        tmp = self.path.with_suffix(".building")
        tmp.unlink(missing_ok=True)
        db = sqlite3.connect(tmp)
        db.executescript(
            "CREATE TABLE chunks (idx INTEGER PRIMARY KEY, id TEXT, doc_id TEXT, heading TEXT, text TEXT,"
            " title TEXT, type TEXT, version TEXT, date TEXT, status TEXT);"
            "CREATE TABLE vectors (dim INTEGER, data BLOB);"
            "CREATE VIRTUAL TABLE chunks_fts USING fts5(text, tokenize='porter unicode61');"
        )
        for i, c in enumerate(chunks):
            d = docs[c.doc_id]
            db.execute("INSERT INTO chunks VALUES (?,?,?,?,?,?,?,?,?,?)",
                       (i, c.id, c.doc_id, c.heading, c.text, d.title, d.type, d.version, d.date, d.status))
            db.execute("INSERT INTO chunks_fts (rowid, text) VALUES (?,?)", (i, c.text))
        db.execute("INSERT INTO vectors VALUES (?,?)", (vectors.shape[1], vectors.tobytes()))
        db.commit()
        db.close()
        tmp.rename(self.path)

    # ---- search -------------------------------------------------------------
    def _allowed(self, flt: dict | None) -> np.ndarray:
        flt = flt or {}
        ok = np.ones(len(self.chunks), dtype=bool)
        for i, c in enumerate(self.chunks):
            if flt.get("type") and c["type"] != flt["type"]:
                ok[i] = False
            if flt.get("current_only") and c["status"] != "current":
                ok[i] = False
        return ok

    def vector_search(self, query: str, k: int, flt: dict | None = None) -> list[tuple[int, float]]:
        scores = self.matrix @ self.embedder.embed_query(query)  # vectors are unit length -> cosine
        scores = np.where(self._allowed(flt), scores, -np.inf)
        top = np.argsort(-scores)[:k]
        return [(int(i), float(scores[i])) for i in top if np.isfinite(scores[i])]

    def bm25_search(self, query: str, k: int, flt: dict | None = None) -> list[tuple[int, float]]:
        q = _fts_query(query)
        if not q:
            return []
        rows = self.db.execute(
            "SELECT rowid, bm25(chunks_fts) AS s FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY s LIMIT 200", (q,)
        ).fetchall()
        ok = self._allowed(flt)
        return [(r["rowid"], -r["s"]) for r in rows if ok[r["rowid"]]][:k]

    def search(self, query: str, mode: str = "hybrid", k: int = 5, flt: dict | None = None) -> list[dict]:
        """mode: vector | bm25 | hybrid (reciprocal rank fusion of the two)."""
        if mode == "vector":
            ranked = self.vector_search(query, k, flt)
        elif mode == "bm25":
            ranked = self.bm25_search(query, k, flt)
        elif mode == "hybrid":
            fused: dict[int, float] = {}
            for results in (self.vector_search(query, 30, flt), self.bm25_search(query, 30, flt)):
                for rank, (i, _) in enumerate(results, 1):
                    fused[i] = fused.get(i, 0.0) + 1.0 / (RRF_K + rank)
            ranked = sorted(fused.items(), key=lambda kv: -kv[1])[:k]
        else:
            raise ValueError(f"unknown mode {mode!r}")
        return [{**self.chunks[i], "score": s, "rank": r} for r, (i, s) in enumerate(ranked, 1)]


def rrf_merge(*ranked_lists: list[dict], k: int = 10) -> list[dict]:
    """Fuse several ranked hit lists (reciprocal rank fusion); re-ranks and dedupes by chunk id."""
    scores: dict[str, float] = {}
    first: dict[str, dict] = {}
    for hits in ranked_lists:
        for rank, h in enumerate(hits, 1):
            scores[h["id"]] = scores.get(h["id"], 0.0) + 1.0 / (RRF_K + rank)
            first.setdefault(h["id"], h)
    best = sorted(scores, key=lambda cid: -scores[cid])[:k]
    return [{**first[cid], "score": scores[cid], "rank": r} for r, cid in enumerate(best, 1)]
