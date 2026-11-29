"""Embedding models behind one tiny interface.

  openrouter (default)  real semantic embeddings from OpenRouter's /embeddings endpoint
  hashing               deterministic bag-of-words stand-in for tests / offline use. It is LEXICAL:
                        it will not match synonyms, so use a real model to see real vector behaviour.
"""
import hashlib
import os
import re

import numpy as np
from dotenv import load_dotenv

load_dotenv()


class HashingEmbedder:
    name = "hashing"
    dim = 512

    def _vec(self, text: str) -> np.ndarray:
        v = np.zeros(self.dim, dtype=np.float32)
        words = re.findall(r"[a-z0-9]+", text.lower())
        for tok in words + [a + "_" + b for a, b in zip(words, words[1:])]:
            h = int.from_bytes(hashlib.md5(tok.encode()).digest()[:8], "little")
            v[h % self.dim] += 1.0 if (h >> 63) & 1 else -1.0
        n = np.linalg.norm(v)
        return v / n if n else v

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        return np.stack([self._vec(t) for t in texts])

    def embed_query(self, text: str) -> np.ndarray:
        return self._vec(text)


class OpenRouterEmbedder:
    """OpenRouter exposes the OpenAI-style embeddings API; any embedding model it lists works."""

    def __init__(self, model: str | None = None):
        from openai import OpenAI

        key = os.environ.get("OPENROUTER_API_KEY")
        if not key:
            raise RuntimeError("Set OPENROUTER_API_KEY in .env (see .env.example).")
        self.model = model or os.environ.get("EMBEDDING_MODEL", "openai/text-embedding-3-small")
        self.name = "or-" + re.sub(r"[^a-z0-9]+", "-", self.model.lower())  # used in index file names
        self.client = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=key)

    def _embed(self, texts: list[str]) -> np.ndarray:
        out = []
        for i in range(0, len(texts), 64):  # batches keep requests small
            resp = self.client.embeddings.create(model=self.model, input=texts[i : i + 64])
            out += [d.embedding for d in sorted(resp.data, key=lambda d: d.index)]
        arr = np.array(out, dtype=np.float32)
        return arr / np.linalg.norm(arr, axis=1, keepdims=True)

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        return self._embed(texts)

    def embed_query(self, text: str) -> np.ndarray:
        return self._embed([text])[0]


_cache: dict[str, object] = {}


def get_embedder(name: str | None = None):
    name = name or os.environ.get("EMBEDDER", "openrouter")
    if name not in _cache:
        _cache[name] = HashingEmbedder() if name == "hashing" else OpenRouterEmbedder()
    return _cache[name]
