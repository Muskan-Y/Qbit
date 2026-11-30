"""Evaluation harness (PRD §15).

Extraction:  precision / recall / F1 / exact-value accuracy against a labeled set.
RAG:         citation coverage, faithfulness proxy (cited text appears in the retrieved passage),
             answer relevancy proxy and latency over a question set.

Usage:
    python -m scripts.evaluate extraction                     # synthetic labeled samples
    python -m scripts.evaluate extraction --labels my.json    # {"file.pdf": {"2024": {"revenue": ...}}}
    python -m scripts.evaluate rag --document <id> --questions qs.json   # needs running DB + index
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.agents.extraction import run_extraction  # noqa: E402
from app.services.parsing import file_type_from_name, parse_document  # noqa: E402

REL_TOL = 0.005  # 0.5% tolerance counts as a correct value


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= REL_TOL * max(abs(a), abs(b), 1e-9)


def evaluate_extraction(labels: dict[str, dict], base_dir: Path) -> dict:
    tp = fp = fn = wrong = 0
    per_file = {}
    for file_name, expected in labels.items():
        path = base_dir / file_name
        doc = parse_document(path.read_bytes(), file_type_from_name(file_name))
        got = run_extraction(doc).values()
        f_tp = f_fp = f_fn = f_wrong = 0
        for year, metrics in expected.items():
            y = int(year)
            for metric, value in metrics.items():
                g = got.get(y, {}).get(metric)
                if g is None:
                    f_fn += 1
                elif _close(g, value):
                    f_tp += 1
                else:
                    f_wrong += 1
        for y, metrics in got.items():
            for metric, value in metrics.items():
                if value is not None and metric not in expected.get(str(y), expected.get(y, {})):
                    f_fp += 1
        per_file[file_name] = {"correct": f_tp, "wrong": f_wrong, "missed": f_fn, "spurious": f_fp}
        tp, fp, fn, wrong = tp + f_tp, fp + f_fp, fn + f_fn, wrong + f_wrong
    precision = tp / (tp + fp + wrong) if tp + fp + wrong else 0.0
    recall = tp / (tp + fn + wrong) if tp + fn + wrong else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4),
            "targets": {"precision": 0.95, "recall": 0.93}, "files": per_file}


def evaluate_rag(document_id: str, questions: list[dict]) -> dict:
    """questions: [{"query": str, "expected_keywords": [str]}]"""
    from app.agents import rag
    from app.agents.chat_graph import plan
    from app.db import SessionLocal
    from app.models import Document
    from app.services.llm import get_llm

    db = SessionLocal()
    doc = db.get(Document, document_id)
    if doc is None:
        raise SystemExit(f"document {document_id} not found")
    rows = []
    for q in questions:
        started = time.perf_counter()
        state = plan(q["query"], doc.user_id, [document_id])
        hits = state.get("hits", [])
        analytics = "\n\n".join(state.get("analytics", []))
        if get_llm().enabled:
            import asyncio

            async def run():
                final = None
                async for ev in get_llm().stream(system=rag.system_prompt(),
                                                 messages=rag.build_messages(q["query"], hits, analytics)):
                    if ev.type == "final":
                        final = ev.message
                return rag.citations_from_message(final, hits)

            answer, citations = asyncio.run(run())
        else:
            answer, citations = rag.fallback_answer(q["query"], hits, analytics)
        latency = time.perf_counter() - started
        faithful = [c for c in citations if c["cited_text"] and any(c["cited_text"][:80] in h.text for h in hits)]
        kws = q.get("expected_keywords", [])
        rows.append({
            "query": q["query"],
            "latency_s": round(latency, 2),
            "citations": len(citations),
            "faithfulness": len(faithful) / len(citations) if citations else None,
            "keyword_recall": sum(k.lower() in answer.lower() for k in kws) / len(kws) if kws else None,
            "context_precision": (sum(any(k.lower() in h.text.lower() for k in kws) for h in hits) / len(hits))
            if hits and kws else None,
        })
    db.close()

    def avg(key):
        vals = [r[key] for r in rows if r[key] is not None]
        return round(statistics.fmean(vals), 3) if vals else None

    return {"n": len(rows), "avg_latency_s": avg("latency_s"), "faithfulness": avg("faithfulness"),
            "answer_relevancy_keyword_recall": avg("keyword_recall"), "context_precision": avg("context_precision"),
            "cited_answer_rate": round(sum(r["citations"] > 0 for r in rows) / len(rows), 3) if rows else None,
            "rows": rows}


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("extraction")
    e.add_argument("--labels", type=Path)
    e.add_argument("--dir", type=Path)
    r = sub.add_parser("rag")
    r.add_argument("--document", required=True)
    r.add_argument("--questions", type=Path, required=True)
    args = p.parse_args()

    if args.cmd == "extraction":
        if args.labels:
            labels, base = json.loads(args.labels.read_text()), args.dir or args.labels.parent
        else:
            from samples.generate import OUT_DIR, main as generate

            generate()
            labels, base = json.loads((OUT_DIR / "ground_truth.json").read_text()), OUT_DIR
        print(json.dumps(evaluate_extraction(labels, base), indent=2))
    else:
        print(json.dumps(evaluate_rag(args.document, json.loads(args.questions.read_text())), indent=2))


if __name__ == "__main__":
    main()
