"""The whole RAG pipeline on one screen: chunk -> embed -> store -> retrieve -> generate.

No framework and no vector database: the 'store' is a numpy matrix and retrieval is a dot product.
"""
import numpy as np

from common.chunking import CHUNKERS
from common.corpus import load_docs
from common.embed import get_embedder
from common.generate import GROUNDED_SYSTEM, format_context, text_of
from langchain_core.messages import HumanMessage, SystemMessage


class NaiveRAG:
    def __init__(self, chunker: str = "fixed", embedder=None):
        self.embedder = embedder or get_embedder()
        # 1. CHUNK: cut every document into pieces
        docs = {d.id: d for d in load_docs()}
        self.chunks = [c for d in docs.values() for c in CHUNKERS[chunker](d)]
        # 2. EMBED + 3. STORE: one unit-length vector per chunk, kept in memory
        self.vectors = self.embedder.embed_documents([c.text for c in self.chunks])
        self.docs = docs

    def retrieve(self, question: str, k: int = 3) -> list[dict]:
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
