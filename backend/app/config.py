"""Application settings, loaded from environment variables / .env."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    app_name: str = "Agentic Financial Analyst"
    environment: Literal["dev", "test", "prod"] = "dev"
    cors_origins: list[str] = ["http://localhost:3000"]
    data_dir: Path = BACKEND_DIR / "data"

    # --- Database: SQLite for local dev, PostgreSQL in docker/prod ---
    database_url: str = ""

    # --- Object storage ---
    storage_backend: Literal["local", "s3"] = "local"
    s3_bucket: str = ""
    s3_region: str = "us-east-1"
    s3_prefix: str = "documents/"

    # --- Vector store ---
    vector_backend: Literal["chroma", "pinecone", "memory"] = "chroma"
    pinecone_api_key: str = ""
    pinecone_index: str = "financial-analyst"
    pinecone_cloud: str = "aws"
    pinecone_region: str = "us-east-1"
    pinecone_embed_model: str = "multilingual-e5-large"
    chunk_size: int = 1200
    chunk_overlap: int = 200
    retrieval_k: int = 8

    # --- LLM (Claude) ---
    # None = auto-detect from ANTHROPIC_API_KEY / ANTHROPIC_AUTH_TOKEN.
    llm_enabled: bool | None = None
    llm_model: str = "claude-opus-5-5"
    llm_server_fallbacks: bool = True
    llm_timeout_seconds: float = 300.0
    chat_effort: Literal["low", "medium", "high", "xhigh", "max"] = "low"
    extraction_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    analysis_effort: Literal["low", "medium", "high", "xhigh", "max"] = "high"
    extraction_max_chars: int = 150_000

    # --- OCR ---
    ocr_engine: Literal["auto", "tesseract", "paddle", "claude", "none"] = "auto"
    ocr_min_chars_per_page: int = 40
    tesseract_cmd: str = ""

    # --- Market data ---
    market_provider: Literal["yahoo", "alphavantage"] = "yahoo"
    alpha_vantage_api_key: str = ""

    # --- Auth ---
    auth_mode: Literal["none", "jwt"] = "none"
    jwt_secret: str = ""
    jwt_jwks_url: str = ""  # Auth0: https://<tenant>/.well-known/jwks.json, Azure AD: .../discovery/v2.0/keys
    jwt_audience: str = ""
    jwt_issuer: str = ""
    dev_user_email: str = "demo@local"

    # --- Plans (reports per calendar month; 0 = unlimited) ---
    plan_report_limits: dict[str, int] = {"free": 5, "pro": 0, "enterprise": 0}
    default_plan: str = "free"

    # --- DCF defaults ---
    risk_free_rate: float = 0.043
    equity_risk_premium: float = 0.055

    @property
    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite:///{(self.data_dir / 'app.db').as_posix()}"

    @property
    def llm_is_enabled(self) -> bool:
        if self.llm_enabled is not None:
            return self.llm_enabled
        return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    return settings
