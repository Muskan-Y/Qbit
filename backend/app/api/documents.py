from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.agents.ingestion import run_ingestion
from app.api.deps import owned_document
from app.db import get_db
from app.finance.charts import auto_charts
from app.agents.context import years_of
from app.models import Document, User
from app.schemas import ExtractRequest, UploadResponse, document_summary, financial_rows
from app.security import audit, get_current_user
from app.services.parsing import file_type_from_name
from app.services.storage import get_storage, object_key
from app.services.vectorstore import get_vector_store

router = APIRouter(tags=["documents"])

MAX_BYTES = 50 * 1024 * 1024
CONTENT_TYPES = {
    "pdf": "application/pdf",
    "html": "text/html",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def _check_magic(file_type: str, data: bytes) -> None:
    head = data[:1024].lstrip().lower()
    ok = {
        "pdf": data[:5] == b"%PDF-",
        "docx": data[:2] == b"PK",
        "html": head.startswith((b"<!doctype", b"<html", b"<?xml", b"<head", b"<body", b"<div", b"<table", b"<p")),
    }[file_type]
    if not ok:
        raise HTTPException(400, f"File content does not look like a valid {file_type.upper()} file")


@router.post("/documents/upload", response_model=UploadResponse, status_code=201)
async def upload_document(
    background: BackgroundTasks,
    file: UploadFile = File(...),
    company_name: str | None = Form(None),
    ticker: str | None = Form(None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    try:
        file_type = file_type_from_name(file.filename or "")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "File exceeds 50 MB limit")
    if not data:
        raise HTTPException(400, "Empty file")
    _check_magic(file_type, data)

    doc = Document(user_id=user.id, file_name=file.filename, file_type=file_type, s3_url="", status="uploaded",
                   company_name=(company_name or "").strip() or None,
                   ticker=(ticker or "").strip().upper()[:16] or None)
    db.add(doc)
    db.flush()
    doc.s3_url = get_storage().put(object_key(user.id, doc.id, file.filename), data, CONTENT_TYPES[file_type])
    db.commit()
    audit(db, user, "document.upload", doc.id, {"file_name": file.filename, "bytes": len(data)})
    background.add_task(run_ingestion, doc.id)
    return UploadResponse(document_id=doc.id, status=doc.status)


@router.get("/documents")
def list_documents(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    docs = db.query(Document).filter(Document.user_id == user.id).order_by(Document.upload_time.desc()).all()
    return [document_summary(d) for d in docs]


@router.get("/documents/{document_id}")
def get_document(document_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    doc = owned_document(db, user, document_id)
    return document_summary(doc) | {
        "financials": financial_rows(doc),
        "validation": doc.validation,
        "analysis": doc.analysis,
        "charts": auto_charts(years_of(doc), doc.analysis or {}) if doc.status == "completed" else [],
        "reports": [{"id": r.id, "generated_at": r.generated_at.isoformat(), "kind": r.kind} for r in doc.reports],
    }


@router.delete("/documents/{document_id}", status_code=204)
def delete_document(document_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    doc = owned_document(db, user, document_id)
    get_vector_store().delete_document(doc.id)
    try:
        get_storage().delete(doc.s3_url)
    except (FileNotFoundError, ValueError):
        pass
    db.delete(doc)
    db.commit()
    audit(db, user, "document.delete", document_id)


@router.post("/documents/{document_id}/reprocess", response_model=UploadResponse)
def reprocess_document(document_id: str, background: BackgroundTasks, db: Session = Depends(get_db),
                       user: User = Depends(get_current_user)):
    doc = owned_document(db, user, document_id)
    if doc.status not in {"completed", "failed"}:
        raise HTTPException(409, f"Document is still processing ({doc.status})")
    doc.status = "uploaded"
    db.commit()
    audit(db, user, "document.reprocess", doc.id)
    background.add_task(run_ingestion, doc.id)
    return UploadResponse(document_id=doc.id, status=doc.status)


@router.post("/extract")
def extract_metrics(body: ExtractRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    doc = owned_document(db, user, body.document_id)
    if body.rerun:
        if doc.status not in {"completed", "failed"}:
            raise HTTPException(409, f"Document is still processing ({doc.status})")
        run_ingestion(doc.id)
        db.expire_all()
        doc = owned_document(db, user, body.document_id)
    if doc.status != "completed":
        raise HTTPException(409, f"Document is not ready (status: {doc.status})")
    audit(db, user, "document.extract", doc.id, {"rerun": body.rerun})
    return {
        "document_id": doc.id,
        "company_name": doc.company_name,
        "ticker": doc.ticker,
        "currency": doc.currency,
        "financials": financial_rows(doc),
        "validation": doc.validation,
    }
