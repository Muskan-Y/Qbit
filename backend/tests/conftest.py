import os
import sys
import tempfile
from pathlib import Path

import pytest

# Configure an isolated, offline environment BEFORE the app (and its cached settings) is imported.
_TMP = Path(tempfile.mkdtemp(prefix="afa-test-"))
os.environ.update({
    "ENVIRONMENT": "test",
    "DATA_DIR": str(_TMP),
    "DATABASE_URL": f"sqlite:///{(_TMP / 'test.db').as_posix()}",
    "VECTOR_BACKEND": "memory",
    "STORAGE_BACKEND": "local",
    "LLM_ENABLED": "false",
    "OCR_ENGINE": "none",
    "AUTH_MODE": "none",
    "PLAN_REPORT_LIMITS": '{"free": 0, "pro": 0, "enterprise": 0}',
})
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from samples.generate import ACME, GLOBEX, build_docx, build_html, build_pdf  # noqa: E402


@pytest.fixture(scope="session")
def sample_files() -> dict[str, Path]:
    out = _TMP / "samples"
    out.mkdir(exist_ok=True)
    return {
        "acme_pdf": build_pdf(ACME, out / "acme_10k.pdf"),
        "acme_docx": build_docx(ACME, out / "acme_annual_report.docx"),
        "globex_html": build_html(GLOBEX, out / "globex_annual_report.html"),
    }


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c
