from pydantic_settings import BaseSettings
from typing import Optional


class Settings(BaseSettings):
    # ── LLM ──────────────────────────────────────────────────────────────────
    openai_api_key: str = ""
    anthropic_api_key: Optional[str] = None
    openai_model_name: str = "gpt-4o-mini"
    fallback_model: str = "gpt-4o-mini"   # cheaper/smaller model for retries

    # ── Database ──────────────────────────────────────────────────────────────
    database_url: str = "postgresql://plumber:plumber@localhost:5432/plumber"

    # ── App ───────────────────────────────────────────────────────────────────
    app_host: str = "0.0.0.0"
    app_port: int = 8000

    # ── Cache ─────────────────────────────────────────────────────────────────
    cache_ttl_seconds: int = 3600   # 1 hour
    cache_enabled: bool = True

    # ── Retry ─────────────────────────────────────────────────────────────────
    max_retries: int = 3
    retry_base_delay: float = 1.0   # seconds; doubles each attempt
    request_timeout: float = 30.0

    # ── RAG ───────────────────────────────────────────────────────────────────
    rag_top_k: int = 3              # how many KB chunks to retrieve

    class Config:
        env_file = ".env"
        extra = "ignore"


settings = Settings()
