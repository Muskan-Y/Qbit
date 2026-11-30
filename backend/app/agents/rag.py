"""RAG Agent: retrieval + grounded answering with native Claude citations."""

from __future__ import annotations

from typing import Any

from app.agents.prompts import RAG_SYSTEM
from app.config import get_settings
from app.services.vectorstore import Hit, get_vector_store


def retrieve(query: str, user_id: str, document_ids: list[str] | None, k: int | None = None) -> list[Hit]:
    k = k or get_settings().retrieval_k
    hits = get_vector_store().search(query, k=k, document_ids=document_ids or None, user_id=user_id)
    seen, unique = set(), []
    for h in hits:  # overlapping chunks often repeat the same passage
        key = h.text[:200]
        if key not in seen:
            seen.add(key)
            unique.append(h)
    return unique


def hit_title(hit: Hit) -> str:
    return f"{hit.metadata.get('file_name', 'document')} — page {hit.metadata.get('page', '?')}"


def build_messages(
    query: str,
    hits: list[Hit],
    analytics: str,
    history: list[dict[str, str]] | None = None,
) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    for turn in (history or [])[-6:]:
        if turn.get("role") in {"user", "assistant"} and turn.get("content"):
            messages.append({"role": turn["role"], "content": turn["content"]})
    if messages and messages[0]["role"] != "user":
        messages = messages[1:]
    # consecutive same-role turns would be merged by the API; keep alternation clean
    if messages and messages[-1]["role"] == "user":
        messages.append({"role": "assistant", "content": "Understood."})

    content: list[dict[str, Any]] = [
        {
            "type": "document",
            "source": {"type": "text", "media_type": "text/plain", "data": h.text},
            "title": hit_title(h),
            "citations": {"enabled": True},
        }
        for h in hits
    ]
    if analytics:
        content.append({"type": "text", "text": f"<computed_analytics>\n{analytics}\n</computed_analytics>"})
    content.append({"type": "text", "text": query})
    messages.append({"role": "user", "content": content})
    return messages


def citations_from_message(message: Any, hits: list[Hit]) -> tuple[str, list[dict[str, Any]]]:
    """Return (answer text with [n] markers, citation list) from a final Claude message."""
    if message is None:
        return "", []
    sources: dict[int, int] = {}  # document_index -> citation number
    citations: list[dict[str, Any]] = []
    parts: list[str] = []
    for block in message.content:
        if getattr(block, "type", None) != "text":
            continue
        parts.append(block.text)
        markers = []
        for c in getattr(block, "citations", None) or []:
            idx = getattr(c, "document_index", None)
            if idx is None or idx >= len(hits):
                continue
            if idx not in sources:
                sources[idx] = len(sources) + 1
                h = hits[idx]
                citations.append({
                    "n": sources[idx],
                    "document_id": h.metadata.get("document_id"),
                    "file_name": h.metadata.get("file_name"),
                    "page": h.metadata.get("page"),
                    "cited_text": getattr(c, "cited_text", "")[:500],
                    "snippet": h.text[:400],
                })
            marker = f"[{sources[idx]}]"
            if marker not in markers:
                markers.append(marker)
        if markers:
            parts.append("".join(markers))
    return "".join(parts).strip(), citations


def system_prompt() -> str:
    return RAG_SYSTEM


def fallback_answer(query: str, hits: list[Hit], analytics: str) -> tuple[str, list[dict[str, Any]]]:
    """Extractive answer used when Claude is not configured."""
    lines = ["_LLM is not configured — showing computed analytics and the most relevant passages._", ""]
    if analytics:
        lines += ["**Computed analytics**", analytics, ""]
    citations = []
    if hits:
        lines.append("**Relevant passages**")
        for i, h in enumerate(hits[:5], start=1):
            snippet = " ".join(h.text.split())[:350]
            lines.append(f"> {snippet}… [{i}]")
            lines.append("")
            citations.append({"n": i, "document_id": h.metadata.get("document_id"),
                              "file_name": h.metadata.get("file_name"), "page": h.metadata.get("page"),
                              "cited_text": snippet, "snippet": h.text[:400]})
    elif not analytics:
        lines.append(f"No passages matched “{query}”. Upload a document or rephrase the question.")
    return "\n".join(lines), citations
