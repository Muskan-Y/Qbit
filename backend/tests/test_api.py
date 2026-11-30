"""End-to-end API tests: upload -> ingestion graph -> extraction -> charts/report/chat/compare/DCF/committee."""

import json

import numpy as np
import pandas as pd
import pytest

from samples.generate import ACME, GLOBEX, truth


def _upload(client, path, **form):
    with open(path, "rb") as fh:
        r = client.post("/api/v1/documents/upload", files={"file": (path.name, fh)}, data=form)
    assert r.status_code == 201, r.text
    return r.json()["document_id"]


@pytest.fixture(scope="module")
def docs(client, sample_files):
    # TestClient runs BackgroundTasks synchronously, so ingestion has finished when upload returns.
    return {
        "acme": _upload(client, sample_files["acme_pdf"]),
        "globex": _upload(client, sample_files["globex_html"], ticker="glbx"),
    }


def test_health_and_status(client):
    assert client.get("/health").json() == {"status": "ok"}
    s = client.get("/api/v1/system/status").json()
    assert s["llm_enabled"] is False and s["vector_backend"] == "memory"


def test_upload_rejects_bad_files(client, tmp_path):
    bad = tmp_path / "x.exe"
    bad.write_bytes(b"MZ")
    with open(bad, "rb") as fh:
        assert client.post("/api/v1/documents/upload", files={"file": ("x.exe", fh)}).status_code == 400
    fake = tmp_path / "fake.pdf"
    fake.write_bytes(b"not a pdf")
    with open(fake, "rb") as fh:
        assert client.post("/api/v1/documents/upload", files={"file": ("fake.pdf", fh)}).status_code == 400


def test_ingestion_pipeline(client, docs):
    d = client.get(f"/api/v1/documents/{docs['acme']}").json()
    assert d["status"] == "completed", d["status_detail"]
    assert d["years"] == [2022, 2023, 2024]
    assert d["page_count"] == 5
    assert d["validation"]["summary"]["fail"] == 0
    assert d["analysis"]["headline"]["trend"] == "positive"
    assert {c["id"] for c in d["charts"]} >= {"revenue_trend", "eps_trend", "margins"}
    expected = truth(ACME)
    for row in d["financials"]:
        for metric, value in expected[row["year"]].items():
            assert row[metric] == pytest.approx(value), (row["year"], metric)

    g = client.get(f"/api/v1/documents/{docs['globex']}").json()
    assert g["ticker"] == "GLBX" and g["analysis"]["headline"]["trend"] == "negative"
    listed = client.get("/api/v1/documents").json()
    assert {x["id"] for x in listed} >= set(docs.values())


def test_extract_endpoint(client, docs):
    r = client.post("/api/v1/extract", json={"document_id": docs["acme"], "rerun": True})
    assert r.status_code == 200
    rev = {row["year"]: row["revenue"] for row in r.json()["financials"]}
    assert rev[2024] == pytest.approx(12_450e6)


def test_chart_endpoint(client, docs):
    r = client.post("/api/v1/chart", json={"document_ids": [docs["acme"]], "metrics": ["revenue", "net_income"],
                                           "kind": "bar"})
    fig = r.json()["charts"][0]["figure"]
    assert [t["type"] for t in fig["data"]] == ["bar", "bar"]
    r = client.post("/api/v1/chart", json={"document_ids": [docs["acme"]], "metrics": ["bogus"]})
    assert r.status_code == 400


def test_compare(client, docs):
    r = client.post("/api/v1/compare", json={"document_ids": [docs["acme"], docs["globex"]],
                                             "metrics": ["revenue", "net_margin"]}).json()
    names = [c["name"] for c in r["companies"]]
    assert len(names) == 2 and len(r["charts"]) == 2
    globex = next(c for c in r["companies"] if c["document_id"] == docs["globex"])
    assert globex["latest"]["revenue"] == pytest.approx(8_450_000e3)


def test_report_deterministic(client, docs):
    r = client.post("/api/v1/report", json={"document_id": docs["acme"]})
    assert r.status_code == 200
    text = r.json()["report_text"]
    assert "Research Summary" in text and "SWOT" in text and "12.45B" in text
    assert client.get(f"/api/v1/reports?document_id={docs['acme']}").json()


def test_chat_fallback_and_stream(client, docs):
    r = client.post("/api/v1/chat", json={"query": "How did revenue grow over the last years?",
                                          "document_ids": [docs["acme"]]}).json()
    assert r["intent"] == "trend"
    assert "CAGR" in r["answer"]
    assert r["charts"], "trend questions should produce a chart"

    r = client.post("/api/v1/chat", json={"query": "What litigation risks does the company face?",
                                          "document_ids": [docs["acme"]]}).json()
    assert any("patent" in c["snippet"].lower() for c in r["citations"])

    with client.stream("POST", "/api/v1/chat/stream",
                       json={"query": "Compare revenue", "document_ids": [docs["acme"], docs["globex"]]}) as s:
        body = "".join(s.iter_text())
    events = [line.split(": ", 1)[1] for line in body.splitlines() if line.startswith("event: ")]
    assert events[0] == "meta" and events[-1] == "final"
    meta = json.loads(body.split("data: ", 1)[1].split("\n", 1)[0])
    assert meta["intent"] == "compare" and meta["charts"]
    assert client.get("/api/v1/chat/history").json()


def test_dcf(client, docs):
    r = client.post("/api/v1/valuation/dcf", json={"document_id": docs["acme"], "use_market_data": False,
                                                   "current_price": 60.0})
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["intrinsic_value"] > 0 and v["current_price"] == 60.0
    assert v["upside"] == pytest.approx((v["intrinsic_value"] / 60 - 1) * 100, abs=0.1)
    assert len(v["sensitivity"]["intrinsic_values"]) == 5 and len(v["charts"]) == 2


def test_committee_rule_based(client, docs):
    r = client.post("/api/v1/committee", json={"document_id": docs["acme"]}).json()
    assert r["mode"] == "rule-based"
    assert r["verdict"]["recommendation"] in {"Strong Buy", "Buy", "Neutral", "Sell", "Strong Sell"}


def test_market_endpoint_with_stubbed_provider(client, monkeypatch):
    from app.services import market_data

    idx = pd.bdate_range("2024-01-01", periods=300)
    close = pd.Series(100 + np.cumsum(np.random.default_rng(0).normal(0.1, 1, 300)), index=idx)
    df = pd.DataFrame({"open": close, "high": close + 1, "low": close - 1, "close": close, "volume": 1e6})
    monkeypatch.setattr(market_data, "_yahoo_history", lambda t, p: df)
    monkeypatch.setattr(market_data, "_yahoo_snapshot", lambda t: {"ticker": t, "price": float(close.iloc[-1]),
                                                                    "beta": 1.1, "market_cap": 1e10})
    r = client.get("/api/v1/market/TEST?period=1y")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["indicators"]["rsi_14"] is not None and body["chart"]["data"]
    assert client.get("/api/v1/market/bad ticker!").status_code == 404


def test_ownership_and_delete(client, docs, sample_files):
    assert client.get("/api/v1/documents/does-not-exist").status_code == 404
    doc_id = _upload(client, sample_files["acme_docx"])
    assert client.delete(f"/api/v1/documents/{doc_id}").status_code == 204
    assert client.get(f"/api/v1/documents/{doc_id}").status_code == 404
    actions = {a["action"] for a in client.get("/api/v1/audit").json()}
    assert {"document.upload", "document.delete", "report.generate"} <= actions
