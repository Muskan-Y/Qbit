"""Vector stores: Chroma (local default), Pinecone (managed), in-memory BM25 (tests / offline)."""

from __future__ import annotations

import json
import logging
import math
import re
import threading
from collections import Counter
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

from app.config import get_settings
from app.services.chunking import Chunk

logger = logging.getLogger(__name__)


@dataclass
class Hit:
    id: str
    text: str
    score: float
    metadata: dict[str, Any]


class VectorStore(Protocol):
    def add(self, chunks: list[Chunk], metadata: dict[str, Any]) -> None: ...
    def search(self, query: str, k: int = 8, document_ids: list[str] | None = None,
               user_id: str | None = None) -> list[Hit]: ...
    def delete_document(self, document_id: str) -> None: ...


def _meta(chunk: Chunk, metadata: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in metadata.items() if v is not None}
    out.update(page=chunk.page, chunk_index=chunk.chunk_index)
    return out


# ---------------------------------------------------------------------------
# In-memory BM25 (persisted to JSON so dev restarts keep the index)
# ---------------------------------------------------------------------------
_TOKEN = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?")


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


class MemoryStore:
    def __init__(self, path: Path | None = None, k1: float = 1.5, b: float = 0.75):
        self.path, self.k1, self.b = path, k1, b
        self.docs: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()
        if path and path.exists():
            self.docs = json.loads(path.read_text(encoding="utf-8"))

    def _save(self) -> None:
        if self.path:
            self.path.write_text(json.dumps(self.docs), encoding="utf-8")

    def add(self, chunks: list[Chunk], metadata: dict[str, Any]) -> None:
        with self._lock:
            for c in chunks:
                self.docs[c.id] = {"text": c.text, "metadata": _meta(c, metadata)}
            self._save()

    def search(self, query, k=8, document_ids=None, user_id=None):
        q = _tokens(query)
        with self._lock:
            pool = [
                (cid, d) for cid, d in self.docs.items()
                if (not document_ids or d["metadata"].get("document_id") in document_ids)
                and (not user_id or d["metadata"].get("user_id") == user_id)
            ]
        if not pool or not q:
            return []
        tokenized = {cid: _tokens(d["text"]) for cid, d in pool}
        avgdl = sum(len(t) for t in tokenized.values()) / len(tokenized)
        df: Counter[str] = Counter()
        for toks in tokenized.values():
            df.update(set(toks))
        n = len(pool)
        scored = []
        for cid, d in pool:
            tf = Counter(tokenized[cid])
            dl = len(tokenized[cid]) or 1
            score = 0.0
            for term in q:
                if term not in tf:
                    continue
                idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
                score += idf * tf[term] * (self.k1 + 1) / (tf[term] + self.k1 * (1 - self.b + self.b * dl / avgdl))
            if score > 0:
                scored.append(Hit(cid, d["text"], score, d["metadata"]))
        return sorted(scored, key=lambda h: h.score, reverse=True)[:k]

    def delete_document(self, document_id: str) -> None:
        with self._lock:
            self.docs = {cid: d for cid, d in self.docs.items() if d["metadata"].get("document_id") != document_id}
            self._save()


# ---------------------------------------------------------------------------
# Chroma
# ---------------------------------------------------------------------------
class ChromaStore:
    def __init__(self, path: Path):
        import chromadb

        self.client = chromadb.PersistentClient(path=str(path))
        self.collection = self.client.get_or_create_collection("financial_chunks", metadata={"hnsw:space": "cosine"})

    def add(self, chunks, metadata):
        for start in range(0, len(chunks), 256):
            batch = chunks[start:start + 256]
            self.collection.upsert(
                ids=[c.id for c in batch],
                documents=[c.text for c in batch],
                metadatas=[_meta(c, metadata) for c in batch],
            )

    @staticmethod
    def _where(document_ids, user_id) -> dict | None:
        clauses = []
        if document_ids:
            clauses.append({"document_id": {"$in": list(document_ids)}})
        if user_id:
            clauses.append({"user_id": user_id})
        if not clauses:
            return None
        return clauses[0] if len(clauses) == 1 else {"$and": clauses}

    def search(self, query, k=8, document_ids=None, user_id=None):
        res = self.collection.query(query_texts=[query], n_results=k, where=self._where(document_ids, user_id))
        hits = []
        for cid, text, meta, dist in zip(res["ids"][0], res["documents"][0], res["metadatas"][0],
                                         res["distances"][0], strict=False):
            hits.append(Hit(cid, text, 1 - float(dist), dict(meta)))
        return hits

    def delete_document(self, document_id):
        self.collection.delete(where={"document_id": document_id})


# ---------------------------------------------------------------------------
# Pinecone (serverless + Pinecone Inference embeddings)
# ---------------------------------------------------------------------------
class PineconeStore:
    DIMENSIONS = {"multilingual-e5-large": 1024, "llama-text-embed-v2": 1024}

    def __init__(self, api_key: str, index_name: str, cloud: str, region: str, model: str):
        from pinecone import Pinecone, ServerlessSpec

        self.pc = Pinecone(api_key=api_key)
        self.model = model
        if not self.pc.has_index(index_name):
            self.pc.create_index(
                name=index_name,
                dimension=self.DIMENSIONS.get(model, 1024),
                metric="cosine",
                spec=ServerlessSpec(cloud=cloud, region=region),
            )
        self.index = self.pc.Index(index_name)

    def _embed(self, texts: list[str], input_type: str) -> list[list[float]]:
        out: list[list[float]] = []
        for start in range(0, len(texts), 90):
            res = self.pc.inference.embed(
                model=self.model, inputs=texts[start:start + 90],
                parameters={"input_type": input_type, "truncate": "END"},
            )
            out += [e["values"] if isinstance(e, dict) else e.values for e in res.data]
        return out

    def add(self, chunks, metadata):
        vectors = self._embed([c.text for c in chunks], "passage")
        records = [
            {"id": c.id, "values": v, "metadata": _meta(c, metadata) | {"text": c.text}}
            for c, v in zip(chunks, vectors, strict=True)
        ]
        for start in range(0, len(records), 100):
            self.index.upsert(vectors=records[start:start + 100])

    def search(self, query, k=8, document_ids=None, user_id=None):
        flt: dict[str, Any] = {}
        if document_ids:
            flt["document_id"] = {"$in": list(document_ids)}
        if user_id:
            flt["user_id"] = {"$eq": user_id}
        res = self.index.query(vector=self._embed([query], "query")[0], top_k=k, include_metadata=True,
                               filter=flt or None)
        hits = []
        for m in res.matches:
            meta = dict(m.metadata or {})
            hits.append(Hit(m.id, meta.pop("text", ""), float(m.score), meta))
        return hits

    def delete_document(self, document_id):
        for ids in self.index.list(prefix=f"{document_id}:"):
            if ids:
                self.index.delete(ids=list(ids))


_override: VectorStore | None = None


@lru_cache
def _build() -> VectorStore:
    s = get_settings()
    if s.vector_backend == "pinecone":
        if not s.pinecone_api_key:
            raise RuntimeError("VECTOR_BACKEND=pinecone requires PINECONE_API_KEY")
        return PineconeStore(s.pinecone_api_key, s.pinecone_index, s.pinecone_cloud, s.pinecone_region,
                             s.pinecone_embed_model)
    if s.vector_backend == "chroma":
        try:
            return ChromaStore(s.data_dir / "chroma")
        except Exception:
            logger.exception("Chroma unavailable; falling back to in-memory BM25 store")
    return MemoryStore(s.data_dir / "bm25_index.json")


def get_vector_store() -> VectorStore:
    return _override or _build()


def set_vector_store(store: VectorStore | None) -> None:
    global _override
    _override = store


def hit_to_dict(hit: Hit) -> dict[str, Any]:
    return asdict(hit)
