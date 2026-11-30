import pytest

from app.agents.extraction import LLMExtraction, YearFinancials, reconcile
from app.finance.table_extractor import MetricValue, extract_financials
from app.services.chunking import chunk_document
from app.services.llm import to_strict_schema
from app.services.parsing import file_type_from_name, parse_document
from samples.generate import ACME, GLOBEX, truth


def _score(got, expected):
    hits = sum(
        1 for y, ms in expected.items() for m, v in ms.items()
        if got.get(y, {}).get(m) is not None and got[y][m].value == pytest.approx(v, rel=1e-6)
    )
    return hits, sum(len(ms) for ms in expected.values())


@pytest.mark.parametrize("key,spec,ftype", [
    ("acme_pdf", ACME, "pdf"), ("acme_docx", ACME, "docx"), ("globex_html", GLOBEX, "html"),
])
def test_deterministic_extraction_accuracy(sample_files, key, spec, ftype):
    doc = parse_document(sample_files[key].read_bytes(), ftype)
    got = extract_financials(doc)
    hits, total = _score(got, truth(spec))
    assert hits == total, f"{key}: {hits}/{total}"
    # precision: nothing extracted that the ground truth does not contain
    extra = [(y, m) for y in got for m in got[y] if m not in truth(spec).get(y, {})]
    assert not extra


def test_parsing_and_chunking(sample_files):
    doc = parse_document(sample_files["acme_pdf"].read_bytes(), "pdf")
    assert len(doc.pages) == 5
    assert "Risk Factors" in doc.pages[1].text
    chunks = chunk_document("doc1", doc, size=300, overlap=50)
    assert all(c.page >= 1 for c in chunks) and len({c.id for c in chunks}) == len(chunks)


def test_file_type_validation():
    assert file_type_from_name("x.HTM") == "html"
    with pytest.raises(ValueError):
        file_type_from_name("malware.exe")


def _year(year, **kw):
    base = {m: None for m in YearFinancials.model_fields if m not in {"fiscal_year", "source_pages"}}
    return YearFinancials(fiscal_year=year, source_pages=[3], **(base | kw))


def test_reconcile_agreement_and_conflict():
    llm = LLMExtraction(company_name="Acme", ticker="ACME", currency="USD", fiscal_year_end="December 31",
                        years=[_year(2024, revenue=100.0, net_income=10.0, capex=-5.0)])
    table = {2024: {"revenue": MetricValue(100.0, "table", 3, 0.9), "net_income": MetricValue(99.0, "regex", 3, 0.8),
                    "cash": MetricValue(7.0, "table", 4, 0.9)}}
    out = reconcile(llm, table)
    y = out.years[2024]
    assert y["revenue"].source == "llm+table" and y["revenue"].confidence > 0.95
    assert y["net_income"].value == 10.0 and out.conflicts[0]["metric"] == "net_income"
    assert y["cash"].value == 7.0
    assert y["capex"].value == 5.0
    assert out.company_name == "Acme" and out.methods == ["llm", "table"]


def test_strict_schema_shape():
    schema = to_strict_schema(LLMExtraction)

    def objects(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                yield node
            for v in node.values():
                yield from objects(v)
        elif isinstance(node, list):
            for v in node:
                yield from objects(v)

    objs = list(objects(schema))
    assert objs
    for o in objs:
        assert o["additionalProperties"] is False
        assert set(o["required"]) == set(o["properties"])
    assert "title" not in schema and "default" not in str(schema)
