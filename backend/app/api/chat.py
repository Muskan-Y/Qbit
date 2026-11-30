from __future__ import annotations

import json
import logging
import time
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.agents import rag
from app.agents.chat_graph import plan
from app.api.deps import owned_document
from app.config import get_settings
from app.db import SessionLocal, get_db
from app.models import ChatHistory, User
from app.schemas import ChatRequest
from app.security import audit, get_current_user
from app.services.llm import get_llm

logger = logging.getLogger(__name__)
router = APIRouter(tags=["chat"])


def _scope(db: Session, user: User, ids: list[str]) -> list[str]:
    for i in ids:
        owned_document(db, user, i)
    return ids


def _save(user_id: str, body: ChatRequest, answer: str, citations: list[dict], latency_ms: int, intent: str) -> None:
    db = SessionLocal()
    try:
        db.add(ChatHistory(user_id=user_id, session_id=body.session_id, query=body.query, response=answer,
                           citations=citations))
        db.commit()
        user = db.get(User, user_id)
        audit(db, user, "chat.query", body.session_id, {"intent": intent, "latency_ms": latency_ms,
                                                        "document_ids": body.document_ids})
    finally:
        db.close()


def _meta(state: dict[str, Any]) -> dict[str, Any]:
    route = state.get("route")
    return {
        "intent": route.intent if route else None,
        "trace": state.get("trace", []),
        "charts": state.get("charts", []),
        "sources": len(state.get("hits", [])),
    }


@router.post("/chat")
async def chat(body: ChatRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    started = time.perf_counter()
    _scope(db, user, body.document_ids)
    state = await run_in_threadpool(plan, body.query, user.id, body.document_ids)
    hits, analytics = state.get("hits", []), "\n\n".join(state.get("analytics", []))
    if get_llm().enabled:
        messages = rag.build_messages(body.query, hits, analytics, [t.model_dump() for t in body.history])
        final = None
        async for event in get_llm().stream(system=rag.system_prompt(), messages=messages,
                                            effort=get_settings().chat_effort):
            if event.type == "final":
                final = event.message
        answer, citations = rag.citations_from_message(final, hits)
    else:
        answer, citations = rag.fallback_answer(body.query, hits, analytics)
    latency = int((time.perf_counter() - started) * 1000)
    meta = _meta(state)
    await run_in_threadpool(_save, user.id, body, answer, citations, latency, meta["intent"] or "")
    return {"answer": answer, "citations": citations, **meta, "latency_ms": latency}


def _sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


@router.post("/chat/stream")
async def chat_stream(body: ChatRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _scope(db, user, body.document_ids)
    user_id = user.id

    async def events() -> AsyncIterator[str]:
        started = time.perf_counter()
        try:
            state = await run_in_threadpool(plan, body.query, user_id, body.document_ids)
            meta = _meta(state)
            yield _sse("meta", meta)
            hits, analytics = state.get("hits", []), "\n\n".join(state.get("analytics", []))
            if get_llm().enabled:
                messages = rag.build_messages(body.query, hits, analytics, [t.model_dump() for t in body.history])
                final = None
                async for event in get_llm().stream(system=rag.system_prompt(), messages=messages,
                                                    effort=get_settings().chat_effort):
                    if event.type == "text":
                        yield _sse("delta", {"text": event.text})
                    else:
                        final = event.message
                answer, citations = rag.citations_from_message(final, hits)
            else:
                answer, citations = rag.fallback_answer(body.query, hits, analytics)
                yield _sse("delta", {"text": answer})
            latency = int((time.perf_counter() - started) * 1000)
            yield _sse("final", {"answer": answer, "citations": citations, "latency_ms": latency})
            await run_in_threadpool(_save, user_id, body, answer, citations, latency, meta["intent"] or "")
        except Exception as exc:
            logger.exception("chat stream failed")
            yield _sse("error", {"message": f"{type(exc).__name__}: {exc}"})

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/chat/history")
def chat_history(session_id: str | None = None, limit: int = 50, db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    q = db.query(ChatHistory).filter(ChatHistory.user_id == user.id)
    if session_id:
        q = q.filter(ChatHistory.session_id == session_id)
    rows = q.order_by(ChatHistory.timestamp.desc()).limit(min(limit, 200)).all()
    return [{"id": r.id, "session_id": r.session_id, "query": r.query, "response": r.response,
             "citations": r.citations, "timestamp": r.timestamp.isoformat()} for r in reversed(rows)]
