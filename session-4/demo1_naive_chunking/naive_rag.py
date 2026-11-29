"""The whole RAG pipeline on one screen: chunk -> embed -> store -> retrieve -> generate.

No framework and no vector database: the 'store' is a numpy matrix and retrieval is a dot product.
"""
import numpy as np

from common.chunking import CHUNKERS
from common.corpus import Doc, load_docs
from common.embed import get_embedder
from common.generate import GROUNDED_SYSTEM, format_context, text_of
from langchain_core.messages import HumanMessage, SystemMessage


class NaiveRAG:
    def __init__(self, chunker: str = "fixed", embedder=None, include_corpus: bool = True):
        self.chunker = chunker
        self.embedder = embedder or get_embedder()
        self.docs: dict[str, Doc] = {}
        self.chunks = []
        self.vectors = None  # (n_chunks, dim) matrix; created on the first add
        if include_corpus:
            for d in load_docs():
                self.docs[d.id] = d
                # 1. CHUNK: cut every document into pieces
                self.chunks += CHUNKERS[chunker](d)
            # 2. EMBED + 3. STORE: one unit-length vector per chunk, kept in memory
            self.vectors = self.embedder.embed_documents([c.text for c in self.chunks])

    def add_document(self, doc: Doc) -> int:
        """Chunk + embed one new document and append it to the in-memory store. Returns chunks added."""
        new = CHUNKERS[self.chunker](doc)
        if not new:
            return 0
        vecs = self.embedder.embed_documents([c.text for c in new])
        self.vectors = vecs if self.vectors is None else np.vstack([self.vectors, vecs])
        self.docs[doc.id] = doc
        self.chunks += new
        return len(new)

    def retrieve(self, question: str, k: int = 3) -> list[dict]:
        if not self.chunks:
            return []
        # 4. RETRIEVE: cosine similarity between the question and every chunk, take the best k
        scores = self.vectors @ self.embedder.embed_query(question)
        top = np.argsort(-scores)[:k]
        out = []
        for rank, i in enumerate(top, 1):
            c, d = self.chunks[i], self.docs[self.chunks[i].doc_id]
            out.append({"id": c.id, "doc_id": c.doc_id, "text": c.text, "heading": c.heading, "title": d.title,
                        "type": d.type, "version": d.version, "date": d.date, "status": d.status,
                        "score": float(scores[i]), "rank": rank})
        return out

    def ask(self, llm, question: str, k: int = 3) -> tuple[str, list[dict]]:
        hits = self.retrieve(question, k)
        # 5. GENERATE: put the chunks in the prompt and let the model answer from them
        msg = llm.invoke([SystemMessage(content=GROUNDED_SYSTEM),
                          HumanMessage(content=f"{format_context(hits)}\n\nQuestion: {question}")])
        return text_of(msg), hits
