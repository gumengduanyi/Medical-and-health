from __future__ import annotations

import json
import math
import uuid
import hashlib
import hmac
import logging
import time
from collections import OrderedDict
from threading import Lock
from dataclasses import asdict, dataclass
from functools import lru_cache
from typing import Any
from urllib import error, request

from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse
from qdrant_client.http.models import Distance, FieldCondition, Filter, HnswConfigDiff, IsEmptyCondition, MatchAny, MatchValue, PayloadField, PointStruct, SearchParams, VectorParams, PointIdsList
from app.core.config import settings
from app.services.ai import shared_cache


@dataclass(frozen=True)
class VectorHit:
    id: str
    title: str
    source_type: str
    content: str
    score: float
    metadata: dict[str, Any]


OLLAMA_TIMEOUT_SECONDS = 30
_LOCAL_HTTP_OPENER = request.build_opener(request.ProxyHandler({}))
_INDEX_LOCK = Lock()
_SEARCH_CACHE_LOCK = Lock()
logger = logging.getLogger(__name__)
_DOCUMENT_EMBEDDINGS: OrderedDict[tuple[str, str, str], tuple[float, tuple[float, ...]]] = OrderedDict()
DOCUMENT_EMBEDDING_CACHE_SIZE = 128
DOCUMENT_EMBEDDING_CACHE_SECONDS = 3600
_SEARCH_CACHE: OrderedDict[tuple, tuple[float, tuple[VectorHit, ...]]] = OrderedDict()
SEARCH_CACHE_SIZE = 256
DOCUMENT_TYPES = frozenset({"knowledge", "public", "drug_leaflet"})
PRIVATE_TYPES = frozenset({"profile", "record", "report_metric", "medicine", "visit"})


def is_document(chunk: Any) -> bool:
    metadata = chunk.metadata
    return (chunk.source_type in DOCUMENT_TYPES
            and not metadata.get("profile_id") and not metadata.get("owner_id") and not metadata.get("member_id")
            and (chunk.source_type != "drug_leaflet" or metadata.get("review_status") == "approved"))


def _document_filter() -> Filter:
    return Filter(must=[
        IsEmptyCondition(is_empty=PayloadField(key="profile_id")),
        IsEmptyCondition(is_empty=PayloadField(key="owner_id")),
        IsEmptyCondition(is_empty=PayloadField(key="member_id")),
        Filter(should=[
            FieldCondition(key="source_type", match=MatchAny(any=["knowledge", "public"])),
            Filter(must=[FieldCondition(key="source_type", match=MatchValue(value="drug_leaflet")),
                         FieldCondition(key="review_status", match=MatchValue(value="approved"))]),
        ]),
    ])


def _is_enabled() -> bool:
    return bool(settings.vector_db_url.strip())


def _client() -> QdrantClient:
    from app.services.ai.ai_planner import check_budget
    return QdrantClient(url=settings.vector_db_url, timeout=check_budget(timeout=10))


def _ollama_json(path: str, payload: dict[str, Any]) -> dict[str, Any]:
    url = f"{settings.local_llm_base_url.rstrip('/')}{path}"
    data = json.dumps(payload).encode("utf-8")
    req = request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    from app.services.ai.ai_planner import check_budget
    with _LOCAL_HTTP_OPENER.open(req, timeout=check_budget(timeout=OLLAMA_TIMEOUT_SECONDS)) as response:
        return json.loads(response.read().decode("utf-8"))


def _normalize(vector: list[float]) -> list[float]:
    if not vector or not all(math.isfinite(value) for value in vector):
        raise ValueError("Embedding must be a nonempty finite vector")
    magnitude = math.hypot(*vector)
    if not math.isfinite(magnitude) or magnitude == 0:
        raise ValueError("Embedding must have a finite nonzero magnitude")
    return [value / magnitude for value in vector]


def embed_text(text: str) -> list[float]:
    return embed_texts([text])[0]


def embed_texts(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    clean_texts = [text.strip() or "空文本" for text in texts]
    try:
        result = _ollama_json("/api/embed", {"model": settings.embedding_model, "input": clean_texts})
    except error.HTTPError as exc:
        if exc.code not in (404, 405):
            raise
        logger.warning("Ollama batch embedding endpoint unsupported; using legacy single-text endpoint")
        result = {"embeddings": [
            _ollama_json("/api/embeddings", {"model": settings.embedding_model, "prompt": text}).get("embedding")
            for text in clean_texts
        ]}
    embeddings = result.get("embeddings")
    if (not isinstance(embeddings, list) or len(embeddings) != len(clean_texts)
            or any(not isinstance(embedding, list) for embedding in embeddings)):
        raise ValueError("Embedding response does not match the input batch")
    vectors = [_normalize([float(value) for value in embedding]) for embedding in embeddings]
    if any(len(vector) != len(vectors[0]) for vector in vectors):
        raise ValueError("Embedding dimensions differ within the batch")
    return vectors


def _document_vectors(texts: list[str]) -> list[list[float]]:
    # Called under _INDEX_LOCK; cache only public document vectors, never personal queries.
    keys = [(settings.local_llm_base_url, settings.embedding_model,
             hashlib.sha256(text.encode()).hexdigest()) for text in texts]
    now = time.monotonic()
    cached = {}
    missing = {}
    for key, text in zip(keys, texts, strict=True):
        entry = _DOCUMENT_EMBEDDINGS.get(key)
        if entry is not None and now - entry[0] < DOCUMENT_EMBEDDING_CACHE_SECONDS:
            cached[key] = entry[1]
            _DOCUMENT_EMBEDDINGS.move_to_end(key)
        else:
            _DOCUMENT_EMBEDDINGS.pop(key, None)
            missing[key] = text
    if missing:
        vectors = embed_texts(list(missing.values()))
        for key, vector in zip(missing, vectors, strict=True):
            cached[key] = tuple(vector)
            _DOCUMENT_EMBEDDINGS[key] = (time.monotonic(), tuple(vector))
        while len(_DOCUMENT_EMBEDDINGS) > DOCUMENT_EMBEDDING_CACHE_SIZE:
            _DOCUMENT_EMBEDDINGS.popitem(last=False)
    return [list(cached[key]) for key in keys]


@lru_cache(maxsize=1)
def embedding_size() -> int:
    return len(embed_text("公共文档向量维度探测"))


def _point_id(chunk_id: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"health-assistant:{settings.vector_collection}:{chunk_id}"))


def ensure_collection() -> None:
    if not _is_enabled():
        return
    client = _client()
    collections = client.get_collections().collections
    if any(collection.name == settings.vector_collection for collection in collections):
        return
    client.create_collection(
        collection_name=settings.vector_collection,
        vectors_config=VectorParams(size=embedding_size(), distance=Distance.COSINE),
        hnsw_config=HnswConfigDiff(m=settings.rag_hnsw_m,
                                   ef_construct=settings.rag_hnsw_ef_construct),
    )


def upsert_documents(chunks: list[Any]) -> None:
    if any(not is_document(chunk) for chunk in chunks):
        raise ValueError("Vector index accepts public knowledge and approved leaflets only; private data is forbidden")
    if not _is_enabled() or not chunks:
        return
    with _INDEX_LOCK:
        ensure_collection()
        client = _client()
        stored = client.retrieve(collection_name=settings.vector_collection,
                                 ids=[_point_id(chunk.id) for chunk in chunks], with_payload=True, with_vectors=False)
        existing = {str(point.id): (point.payload or {}).get("document_digest") for point in stored}
        pending = []
        for chunk in chunks:
            payload = {
                **chunk.metadata,
                "chunk_id": chunk.id,
                "title": chunk.title,
                "source_type": chunk.source_type,
                "content": chunk.content,
            }
            digest = hashlib.sha256(json.dumps(
                {"payload": payload, "embedding_model": settings.embedding_model},
                sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            if existing.get(_point_id(chunk.id)) == digest:
                continue
            payload["document_digest"] = digest
            pending.append((chunk, payload))
        points = []
        for start in range(0, len(pending), 32):
            batch = pending[start:start + 32]
            vectors = _document_vectors([chunk.content for chunk, _ in batch])
            points.extend(PointStruct(id=_point_id(chunk.id), vector=vector, payload=payload)
                          for (chunk, payload), vector in zip(batch, vectors, strict=True))
        if points:
            client.upsert(collection_name=settings.vector_collection, points=points, wait=True)
            with _SEARCH_CACHE_LOCK:
                _SEARCH_CACHE.clear()


def search(message: str, limit: int | None = None, *, corpus_revision: str = "") -> list[VectorHit]:
    if not _is_enabled():
        return []

    result_limit = limit or settings.rag_top_k
    query_hash = hashlib.sha256(message.strip().encode("utf-8")).hexdigest()
    cache_key = (settings.vector_db_url, settings.vector_collection,
                 f"{settings.local_llm_base_url}:{settings.embedding_model}:{settings.rag_vector_hnsw_ef}",
                 query_hash, result_limit, corpus_revision)
    # The current approved corpus revision also invalidates other workers' caches.
    # HMAC prevents offline guessing of question text from cache keys.
    shared_key = "health:documents:v1:" + hmac.new(
        settings.auth_token_secret.encode(), json.dumps(cache_key).encode(), hashlib.sha256).hexdigest()
    now = time.monotonic()
    if settings.rag_vector_cache_seconds > 0:
        with _SEARCH_CACHE_LOCK:
            cached = _SEARCH_CACHE.get(cache_key)
            if cached is not None and now - cached[0] < settings.rag_vector_cache_seconds:
                _SEARCH_CACHE.move_to_end(cache_key)
                return [VectorHit(hit.id, hit.title, hit.source_type, hit.content, hit.score, dict(hit.metadata))
                        for hit in cached[1]]
            _SEARCH_CACHE.pop(cache_key, None)

    if corpus_revision:
        cached = shared_cache.get(shared_key)
        if cached is not None:
            try:
                if not isinstance(cached, list) or len(cached) > result_limit:
                    raise ValueError("Invalid cached result shape")
                hits = [VectorHit(**item) for item in cached]
                if any(not is_document(hit) or not math.isfinite(hit.score)
                       or not all(isinstance(value, str) for value in (hit.id, hit.title, hit.content)) for hit in hits):
                    raise ValueError("Cache contains non-public or invalid document hits")
                return hits
            except (ValueError, TypeError, AttributeError):
                logger.warning("Rejected invalid shared document cache result; querying source")

    client = _client()
    if settings.vector_collection not in {collection.name for collection in client.get_collections().collections}:
        return []
    query_filter = _document_filter()
    result = client.search(
        collection_name=settings.vector_collection,
        query_vector=embed_text(message),
        query_filter=query_filter,
        limit=result_limit,
        with_payload=True,
        search_params=SearchParams(hnsw_ef=settings.rag_vector_hnsw_ef),
    )

    hits: list[VectorHit] = []
    for item in result:
        payload = item.payload or {}
        hits.append(
            VectorHit(
                id=str(payload.get("chunk_id", item.id)),
                title=str(payload.get("title", "检索片段")),
                source_type=str(payload.get("source_type", "vector")),
                content=str(payload.get("content", "")),
                score=float(item.score or 0.0),
                metadata={key: value for key, value in payload.items() if key not in {"chunk_id", "title", "source_type", "content"}},
            )
        )
    if corpus_revision and all(is_document(hit) for hit in hits):
        shared_cache.set(shared_key, [asdict(hit) for hit in hits])
    if settings.rag_vector_cache_seconds > 0:
        with _SEARCH_CACHE_LOCK:
            _SEARCH_CACHE[cache_key] = (time.monotonic(), tuple(hits))
            _SEARCH_CACHE.move_to_end(cache_key)
            while len(_SEARCH_CACHE) > SEARCH_CACHE_SIZE:
                _SEARCH_CACHE.popitem(last=False)
    return hits


def reconcile_documents(chunks: list[Any], *, apply: bool = False) -> dict[str, int | bool]:
    """Audit first; explicitly synchronize documents and remove only identified legacy private points."""
    if any(not is_document(chunk) for chunk in chunks):
        raise ValueError("Cannot reconcile private or unreviewed documents")
    if not _is_enabled():
        raise ValueError("Vector database is not configured")
    client = _client()
    if settings.vector_collection not in {c.name for c in client.get_collections().collections}:
        if apply:
            upsert_documents(chunks)
        return {"apply": apply, "private_points": 0, "stale_documents": 0, "documents": len(chunks)}
    current_ids = {_point_id(chunk.id) for chunk in chunks}
    private, stale = [], []
    offset = None
    while True:
        points, offset = client.scroll(collection_name=settings.vector_collection, offset=offset,
                                       limit=256, with_payload=True, with_vectors=False)
        for point in points:
            payload = point.payload or {}
            if payload.get("profile_id") or payload.get("owner_id") or payload.get("member_id") or payload.get("source_type") in PRIVATE_TYPES:
                private.append(point.id)
            elif payload.get("source_type") in DOCUMENT_TYPES and str(point.id) not in current_ids:
                stale.append(point.id)
        if offset is None:
            break
    if apply:
        # Sync must succeed before removing old data. Never delete the collection or business records.
        upsert_documents(chunks)
        for ids in ([pid for pid in private if str(pid) not in current_ids], stale):
            for start in range(0, len(ids), 256):
                client.delete(collection_name=settings.vector_collection,
                              points_selector=PointIdsList(points=ids[start:start + 256]), wait=True)
        with _SEARCH_CACHE_LOCK:
            _SEARCH_CACHE.clear()
    return {"apply": apply, "private_points": len(private), "stale_documents": len(stale), "documents": len(chunks)}