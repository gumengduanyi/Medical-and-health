from __future__ import annotations

import logging
import re
from typing import Any

from app.schemas.models import RagSource
from app.services.ai.ai_citations import citation_statements
from app.services.ai.rag_retrieval import RagChunk, _CITATION_PATTERN

logger = logging.getLogger(__name__)


def _truncate(text: str, limit: int = 140) -> str:
    clean = re.sub(r"\s+", " ", text).strip()
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1] + "…"


def _format_sources(chunks: list[RagChunk], scores: dict[str, float]) -> list[RagSource]:
    sources: list[RagSource] = []
    for chunk in chunks:
        sources.append(
            RagSource(
                id=chunk.id,
                title=chunk.title,
                source_type=chunk.source_type,
                excerpt=_truncate(chunk.content),
                score=round(scores.get(chunk.id, 0.0), 3),
                metadata=chunk.metadata,
            )
        )
    return sources


def _prepare_evidence(hits: list[RagChunk], scores: dict[str, float], web_sources: list[RagSource]) -> list[dict[str, Any]]:
    packets: list[dict[str, Any]] = []
    for chunk in hits:
        source = _format_sources([chunk], scores)[0]
        packets.append({"citation_id": f"E{len(packets) + 1}", "source": source, "content": chunk.content})
    for source in web_sources:
        packets.append({"citation_id": f"E{len(packets) + 1}", "source": source, "content": source.excerpt})

    bound_packets = []
    for packet in packets:
        citation_id = packet["citation_id"]
        source = packet["source"]
        source_metadata = {**source.metadata, "citation_id": citation_id}
        bound_source = source.model_copy(update={"metadata": source_metadata})
        bound_packets.append({**packet, "source": bound_source})
    return bound_packets


def _bind_cited_sources(answer: str, evidence: list[dict[str, Any]]) -> list[RagSource] | None:
    evidence_by_id = {packet["citation_id"]: packet["source"] for packet in evidence}
    cited_ids = list(dict.fromkeys(_CITATION_PATTERN.findall(answer)))
    if any(citation_id not in evidence_by_id for citation_id in cited_ids):
        return None
    if evidence:
        statements = citation_statements(answer)
        for statement in statements:
            if _CITATION_PATTERN.search(statement):
                continue
            if statement.startswith(("一般健康知识：", "一般健康知识:")):
                continue
            return None
    return [evidence_by_id[citation_id] for citation_id in cited_ids]


def _web_claims_supported(answer: str, evidence: list[dict[str, Any]]) -> bool:
    by_id = {packet["citation_id"]: packet["source"] for packet in evidence}
    for statement in citation_statements(answer):
        cited = [by_id[citation_id] for citation_id in _CITATION_PATTERN.findall(statement)
                 if citation_id in by_id]
        claim = re.sub(
            r"(?:尚未|未能|未|无法|不能)(?:核实|确认|验证|证明)(?:是否(?:为|是)?)?"
            r"(?:官方原文|官方来源|最新版本|最新指南|现行版本|官方|最新|现行|权威)", "", statement)
        if re.search(r"最新|现行|最新版|截至目前", claim) and not any(
            source.metadata.get("currentness_verified") is True for source in cited
        ):
            logger.warning("AI search citation rejected: currentness not verified")
            return False
        if re.search(r"官方|权威", claim) and not any(
            source.metadata.get("official_source_verified") is True for source in cited
        ):
            logger.warning("AI search citation rejected: official source not verified")
            return False
    return True
