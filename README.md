# Agentic Financial Analyst

Multi-agent AI platform that ingests annual reports / SEC filings (PDF, HTML, DOCX), extracts and validates financial statements, and answers questions with cited sources. It also generates charts and research reports, runs DCF valuations and technical analysis, and convenes an AI investment committee.

**Stack:** FastAPI · LangGraph · Claude (`claude-opus-5-5`, Anthropic SDK) · pdfplumber/PyMuPDF · Tesseract/PaddleOCR/Claude vision · Chroma/Pinecone · PostgreSQL/SQLite · S3/local · Plotly · Next.js + TypeScript + Tailwind

## Quick start

```bash
# Backend
cd backend
python -m venv .venv && .venv/Scripts/activate        # Windows (source .venv/bin/activate on macOS/Linux)
pip install -r requirements.txt
cp ../.env.example ../.env                              # set ANTHROPIC_API_KEY
uvicorn app.main:app --reload --port 8000               # http://localhost:8000/docs

# Frontend
cd frontend
npm install
npm run dev                                             # http://localhost:3000

# Sample documents with ground truth
cd backend && python -m samples.generate                # backend/samples/out/
```

Docker: `docker compose up --build` (PostgreSQL + backend + frontend).

Without `ANTHROPIC_API_KEY` the platform still runs. Extraction falls back to deterministic table/regex parsing, chat returns computed analytics plus the most relevant passages, reports use a template, and the committee is rule-based.

## Architecture

```
Next.js ──► FastAPI /api/v1 ──► LangGraph workflows
                                 │
  Ingestion graph:  parse ─► [OCR Agent] ─┬─► Extraction Agent ─► Validation Agent ─► Trend Agent ─┬─► persist
                                          └─► Vectorization (chunk + embed) ────────────────────────┘
  Chat graph:       Orchestrator ─┬─► RAG Agent (retrieve) ─┬─► Visualization Agent ─► Reasoning Agent (streamed, cited)
                                  ├─► Analytics (trend/DCF) ┤
                                  └─► Market Agent ─────────┘
  Committee graph:  evidence ─┬─► Bull ─┬─► Judge ─► {recommendation, confidence}
                              ├─► Bear  ┤
                              ├─► Neutral┤
                              └─► Risk ─┘
Storage: PostgreSQL (metadata, financials, reports, chat, audit) · S3/local (files) · Chroma/Pinecone (chunks)
```

| Agent | Implementation |
|---|---|
| Orchestrator | `app/agents/chat_graph.py` – keyword router, Claude structured-output router as fallback |
| OCR | `app/services/ocr.py` – Tesseract → PaddleOCR → Claude vision |
| Financial Extraction | `app/agents/extraction.py` + `app/finance/table_extractor.py` – Claude structured outputs reconciled with table/regex parsing (unit headers, derived EBITDA/FCF/debt) |
| Validation | `app/finance/validation.py` – revenue ≥ 0, A = L + E, EPS ≈ NI/shares, FCF identity, unit-jump and cross-source checks |
| Trend Analysis | `app/finance/trends.py` – YoY, CAGR, margins, ratios, health score |
| Visualization | `app/finance/charts.py` – Plotly specs (trend, growth, margins, comparison, price+RSI+MACD, DCF sensitivity) |
| RAG | `app/agents/rag.py` – page-aware chunks, Claude native citations |
| Report Generator | `app/agents/report.py` – executive summary, SWOT, risks |
| Market Intelligence / Technical | `app/services/market_data.py`, `app/finance/indicators.py` – Yahoo/Alpha Vantage; SMA, EMA, RSI, MACD, Bollinger |
| DCF Valuation | `app/finance/dcf.py`, `app/agents/specialists.py` – revenue fade, FCF margin, CAPM WACC, Gordon terminal value, sensitivity grid |
| Investment Committee | `app/agents/committee.py` – parallel bull/bear/neutral/risk agents + judge, shared prompt-cached evidence |

## API (`/api/v1`, OpenAPI at `/docs`)

| Method | Path | Purpose |
|---|---|---|
| POST | `/documents/upload` | Upload PDF/HTML/DOCX (+ optional `company_name`, `ticker`); ingestion starts automatically |
| GET | `/documents`, `/documents/{id}` | Status, financials with provenance, validation, analytics, auto charts |
| POST | `/documents/{id}/reprocess` · DELETE `/documents/{id}` | Re-run pipeline · delete file, vectors, rows |
| POST | `/extract` | Extracted metrics (`rerun: true` re-extracts synchronously) |
| POST | `/chat` · `/chat/stream` | Cited answers (JSON or SSE: `meta`, `delta`, `final`, `error`) |
| POST | `/chart` | `auto`, `line`, `bar`, `growth`, `margins`, `compare` |
| POST | `/report` · GET `/reports` | Research report (plan quota enforced) |
| POST | `/compare` | Multi-company comparison |
| POST | `/valuation/dcf` | DCF with overridable assumptions |
| POST | `/committee` | Multi-agent investment committee |
| GET | `/market/{ticker}` | Snapshot, performance, indicators, chart |
| GET | `/system/status`, `/audit`, `/chat/history` | Capabilities, audit trail, history |

## Testing and evaluation

```bash
cd backend
python -m pytest                                    # unit, end-to-end API, and Claude-integration tests (fake Messages API)
python -m scripts.evaluate extraction               # precision/recall/F1 vs labeled set (PRD targets 95%/93%)
python -m scripts.evaluate rag --document <id> --questions scripts/rag_questions.json
```

## Configuration

See [.env.example](.env.example). Key switches: `VECTOR_BACKEND` (chroma|pinecone|memory), `STORAGE_BACKEND` (local|s3, SSE-AES256), `DATABASE_URL`, `OCR_ENGINE`, `MARKET_PROVIDER`, `AUTH_MODE` (none|jwt, with Auth0/Azure AD JWKS or HS256), `PLAN_REPORT_LIMITS`.

Server-side refusal fallbacks (`fallbacks: "default"`) are enabled by default for Claude requests. Set `LLM_SERVER_FALLBACKS=false` to disable them.

_Outputs are for informational purposes only and are not investment advice._
