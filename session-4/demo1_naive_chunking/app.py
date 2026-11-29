"""Demo 1 UI - upload your own files into the naive in-memory vector store and query them.

  streamlit run demo1_naive_chunking/app.py        (from the session-4 folder)

The store lives in this browser session only: restart or 'Reset store' and uploads are gone.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # `streamlit run` doesn't use -m

import streamlit as st

from common.chunking import CHUNKERS
from demo1_naive_chunking.loaders import SUPPORTED, file_to_doc
from demo1_naive_chunking.naive_rag import NaiveRAG

st.set_page_config(page_title="Naive RAG - upload", layout="wide")
st.title("Naive RAG: upload files into the vector store")
st.caption("chunk -> embed -> store (numpy matrix in memory) -> retrieve (dot product) -> generate")

ss = st.session_state
ss.setdefault("uploads", {})  # file name -> Doc, kept so a chunker change can re-chunk them

# ---- sidebar: settings ---------------------------------------------------------
with st.sidebar:
    st.header("Settings")
    chunker = st.selectbox("Chunker", list(CHUNKERS), index=list(CHUNKERS).index("structure"))
    include_corpus = st.checkbox("Include sample corpus (Helio Robotics)", value=False)
    k = st.slider("Top k chunks", 1, 10, 3)
    if st.button("Reset store", use_container_width=True):
        ss.uploads = {}
        ss.pop("rag", None)
        st.rerun()


def build_store(chunker: str, include_corpus: bool) -> NaiveRAG:
    rag = NaiveRAG(chunker, include_corpus=include_corpus)
    for doc in ss.uploads.values():
        rag.add_document(doc)
    return rag


settings = (chunker, include_corpus)
if ss.get("rag_settings") != settings or "rag" not in ss:
    try:
        with st.spinner(f"Building store with the '{chunker}' chunker..."):
            ss.rag = build_store(chunker, include_corpus)
            ss.rag_settings = settings
    except Exception as e:  # usually a missing OPENROUTER_API_KEY
        st.error(f"Could not build the store: {e}")
        st.info("Set OPENROUTER_API_KEY in .env, or run offline with `EMBEDDER=hashing streamlit run ...`.")
        st.stop()
rag: NaiveRAG = ss.rag

# ---- 1. upload -----------------------------------------------------------------
st.subheader("1. Upload")
files = st.file_uploader(f"Files ({', '.join('.' + e for e in SUPPORTED)})", type=SUPPORTED,
                         accept_multiple_files=True)
if st.button("Add to vector store", type="primary", disabled=not files):
    for f in files:
        if f.name in ss.uploads:
            st.warning(f"{f.name} is already in the store - skipped.")
            continue
        try:
            doc = file_to_doc(f.name, f.getvalue())
            with st.spinner(f"Chunking and embedding {f.name}..."):
                n = rag.add_document(doc)
            ss.uploads[f.name] = doc
            st.success(f"{f.name} -> {n} chunks ({len(doc.text):,} characters)")
        except Exception as e:
            st.error(f"{f.name}: {e}")

# ---- 2. what is in the store ---------------------------------------------------
st.subheader("2. Vector store")
c1, c2, c3, c4 = st.columns(4)
c1.metric("Documents", len(rag.docs))
c2.metric("Chunks", len(rag.chunks))
c3.metric("Vector dim", 0 if rag.vectors is None else rag.vectors.shape[1])
c4.metric("Embedder", rag.embedder.name)

uploaded_ids = {d.id for d in ss.uploads.values()}
for name, doc in ss.uploads.items():
    chunks = [c for c in rag.chunks if c.doc_id == doc.id]
    with st.expander(f"{name} - {len(chunks)} chunks"):
        for c in chunks:
            st.markdown(f"**{c.id}**" + (f" · _{c.heading}_" if c.heading else "") + f" · {len(c.text)} chars")
            st.code(c.text, language=None, wrap_lines=True)
if not rag.chunks:
    st.info("The store is empty - upload a file above (or tick 'Include sample corpus').")

# ---- 3. ask --------------------------------------------------------------------
st.subheader("3. Ask")
question = st.text_input("Question", placeholder="Ask something about your uploaded files")
use_llm = st.checkbox("Generate an answer with the LLM (needs OPENROUTER_API_KEY)", value=True)
if st.button("Ask", disabled=not (question and rag.chunks)):
    try:
        if use_llm:
            from common.llm import get_llm

            with st.spinner("Retrieving and generating..."):
                answer, hits = rag.ask(get_llm(), question, k)
            st.markdown("#### Answer")
            st.markdown(answer)
        else:
            hits = rag.retrieve(question, k)
    except Exception as e:
        st.error(str(e))
        st.stop()
    st.markdown("#### Retrieved chunks")
    for h in hits:
        tag = " (uploaded)" if h["doc_id"] in uploaded_ids else ""
        with st.expander(f"#{h['rank']}  score={h['score']:.3f}  {h['id']}  - {h['title']}{tag}", expanded=True):
            st.text(h["text"])
