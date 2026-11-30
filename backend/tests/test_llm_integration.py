"""Exercises every Claude code path against a local fake Messages API.

Verifies the real SDK accepts our request shapes (structured outputs, effort, server-side fallbacks,
citations-enabled documents, prompt caching) and that responses (JSON, SSE streams, citations) parse.
"""

import json
import socket
import threading
import time

import pytest
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

REQUESTS: list[dict] = []


def _example(schema: dict, defs: dict) -> object:
    """Minimal valid instance for a JSON schema."""
    if "$ref" in schema:
        return _example(defs[schema["$ref"].split("/")[-1]], defs)
    if "anyOf" in schema:
        options = [s for s in schema["anyOf"] if s.get("type") != "null"]
        return _example(options[0], defs)
    if "enum" in schema:
        return schema["enum"][0]
    t = schema.get("type")
    if t == "object":
        return {k: _example(v, defs) for k, v in schema.get("properties", {}).items()}
    if t == "array":
        return [_example(schema["items"], defs)] if schema["items"].get("type") == "string" else []
    return {"string": "stub", "number": 1.0, "integer": 70, "boolean": True}.get(t)


def _sse(event: dict) -> str:
    return f"event: {event['type']}\ndata: {json.dumps(event)}\n\n"


def _stream_events(model: str, text: str, with_citation: bool):
    yield _sse({"type": "message_start", "message": {
        "id": "msg_fake", "type": "message", "role": "assistant", "model": model, "content": [],
        "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 1}}})
    yield _sse({"type": "content_block_start", "index": 0,
                "content_block": {"type": "text", "text": "", "citations": [] if with_citation else None}})
    if with_citation:
        yield _sse({"type": "content_block_delta", "index": 0, "delta": {"type": "citations_delta", "citation": {
            "type": "char_location", "cited_text": "patent infringement lawsuit", "document_index": 0,
            "document_title": "doc", "start_char_index": 0, "end_char_index": 27}}})
    for i in range(0, len(text), 8):
        yield _sse({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text[i:i + 8]}})
    yield _sse({"type": "content_block_stop", "index": 0})
    yield _sse({"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                "usage": {"output_tokens": 20}})
    yield _sse({"type": "message_stop"})


fake = FastAPI()


@fake.post("/v1/messages")
async def messages(request: Request):
    body = await request.json()
    REQUESTS.append({"body": body, "headers": dict(request.headers)})
    model = body["model"]
    fmt = (body.get("output_config") or {}).get("format")
    if body.get("stream"):
        has_docs = any(isinstance(m["content"], list) and any(b.get("type") == "document" for b in m["content"])
                       for m in body["messages"])
        text = "The company faces a patent lawsuit." if has_docs else "# Report\nGenerated narrative."
        return StreamingResponse(_stream_events(model, text, has_docs), media_type="text/event-stream")
    text = json.dumps(_example(fmt["schema"], fmt["schema"].get("$defs", {}))) if fmt else "transcribed"
    return JSONResponse({"id": "msg_fake", "type": "message", "role": "assistant", "model": model,
                         "content": [{"type": "text", "text": text}], "stop_reason": "end_turn",
                         "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 10}})


@pytest.fixture(scope="module")
def llm_enabled(monkeypatch_module):
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    server = uvicorn.Server(uvicorn.Config(fake, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)

    from app.config import get_settings
    from app.services.llm import ClaudeClient, set_llm

    monkeypatch_module.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{port}")
    monkeypatch_module.setenv("ANTHROPIC_API_KEY", "sk-test")
    set_llm(ClaudeClient(settings=get_settings().model_copy(update={"llm_enabled": True})))
    yield
    set_llm(None)
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture(scope="module")
def monkeypatch_module():
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()


@pytest.fixture(scope="module")
def doc_id(client, sample_files, llm_enabled):
    with open(sample_files["acme_pdf"], "rb") as fh:
        r = client.post("/api/v1/documents/upload", files={"file": ("acme_llm.pdf", fh)})
    return r.json()["document_id"]


def _calls(predicate):
    return [r for r in REQUESTS if predicate(r["body"])]


def test_extraction_request_shape(client, doc_id):
    d = client.get(f"/api/v1/documents/{doc_id}").json()
    assert d["status"] == "completed"
    assert "llm+table" not in str(d["financials"])  # stub LLM returns no years; table values kept
    assert d["company_name"] == "stub"  # identity came from the structured LLM output
    extraction = _calls(lambda b: "Extract the financial statements" in json.dumps(b["messages"]))[0]
    body, headers = extraction["body"], extraction["headers"]
    assert body["model"] == "claude-opus-5-5"
    assert body["output_config"]["effort"] == "medium"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in headers["anthropic-beta"]
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert "thinking" not in body and "temperature" not in body


def test_streaming_chat_with_citations(client, doc_id):
    r = client.post("/api/v1/chat", json={"query": "What lawsuits is the company involved in?",
                                          "document_ids": [doc_id]})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["answer"].endswith("[1]")
    assert out["citations"][0]["cited_text"] == "patent infringement lawsuit"
    assert out["citations"][0]["page"] is not None
    chat_req = _calls(lambda b: b.get("stream") and any(
        isinstance(m["content"], list) and m["content"][0].get("type") == "document" for m in b["messages"]))[-1]
    doc_block = chat_req["body"]["messages"][-1]["content"][0]
    assert doc_block["citations"] == {"enabled": True} and doc_block["source"]["type"] == "text"
    assert chat_req["body"]["output_config"] == {"effort": "low"}
    # non-keyword query -> LLM router (structured, low effort)
    assert _calls(lambda b: (b.get("output_config") or {}).get("effort") == "low" and "format" in b["output_config"])


def test_sse_stream_endpoint(client, doc_id):
    with client.stream("POST", "/api/v1/chat/stream", json={"query": "Any litigation?", "document_ids": [doc_id]}) as s:
        body = "".join(s.iter_text())
    assert "event: delta" in body and "event: final" in body and "event: error" not in body


def test_llm_report(client, doc_id):
    r = client.post("/api/v1/report", json={"document_id": doc_id})
    assert r.status_code == 200
    assert "Generated narrative" in r.json()["report_text"]
    req = _calls(lambda b: "Write the research summary" in json.dumps(b["messages"]))[-1]["body"]
    assert req["stream"] is True and req["output_config"]["effort"] == "high"


def test_llm_committee_graph(client, doc_id):
    before = len(REQUESTS)
    r = client.post("/api/v1/committee", json={"document_id": doc_id})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["mode"] == "llm"
    assert out["verdict"]["recommendation"] == "Strong Buy" and 0 <= out["verdict"]["confidence"] <= 100
    assert out["risk"]["debt_risk"]["level"] == "low"
    calls = REQUESTS[before:]
    assert len(calls) == 5  # bull, bear, neutral, risk, judge
    evidence_blocks = [c["body"]["messages"][0]["content"][0] for c in calls]
    assert all(b.get("cache_control") == {"type": "ephemeral"} for b in evidence_blocks)
    assert len({b["text"] for b in evidence_blocks}) == 1  # identical cached prefix
