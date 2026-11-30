from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models import Document, User


def owned_document(db: Session, user: User, document_id: str, require_completed: bool = False) -> Document:
    doc = db.get(Document, document_id)
    if doc is None or doc.user_id != user.id:
        raise HTTPException(404, "Document not found")
    if require_completed and doc.status != "completed":
        raise HTTPException(409, f"Document is not ready (status: {doc.status})")
    return doc


def owned_documents(db: Session, user: User, ids: list[str]) -> list[Document]:
    docs = [owned_document(db, user, i, require_completed=True) for i in dict.fromkeys(ids)]
    return docs
