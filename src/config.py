"""Configuration for YourIT Real-Time Multi-Tenant Database Agent."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
# Load .env from Project 2 or fallback to Project 1's .env for shared LLM keys
if (BASE_DIR / ".env").exists():
    load_dotenv(BASE_DIR / ".env")
else:
    load_dotenv(BASE_DIR.parent / "sales-outreach-automation-langgraph" / ".env")


def _load_api_keys_json() -> dict[str, str]:
    raw = os.getenv("API_KEYS_JSON", "").strip()
    if not raw:
        return {}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("API_KEYS_JSON must be a JSON object mapping sha256_hash -> tenant_id.")
    return {str(k).strip().lower(): str(v).strip() for k, v in data.items()}


@dataclass(frozen=True)
class Settings:
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "").strip()
    groq_api_key: str = os.getenv("GROQ_API_KEY", "").strip()
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    groq_model: str = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()
    groq_fallback_models: tuple[str, ...] = (
        "openai/gpt-oss-20b",
        "qwen/qwen3.8-27b",
    )
    db_path: str = os.getenv(
        "REALTIME_DB_PATH", str(BASE_DIR / "database" / "enterprise.db")
    ).strip()
    database_url: str = os.getenv("DATABASE_URL", "").strip()
    audit_db_path: str = os.getenv(
        "AUDIT_DB_PATH", str(BASE_DIR / "database" / "db_agent_audit.db")
    ).strip()
    max_rows_limit: int = int(os.getenv("MAX_ROWS_LIMIT", "50"))
    sql_timeout_s: float = float(os.getenv("SQL_TIMEOUT_S", "5.0"))
    app_env: str = os.getenv("APP_ENV", "development").strip().lower()
    db_backend: str = os.getenv("DB_BACKEND", "").strip().lower()
    pg_pool_min_size: int = int(os.getenv("PG_POOL_MIN_SIZE", "1"))
    pg_pool_max_size: int = int(os.getenv("PG_POOL_MAX_SIZE", "10"))
    pg_introspect_url: str = os.getenv("PG_INTROSPECT_URL", "").strip()
    pg_redactor_url: str = os.getenv("PG_REDACTOR_URL", "").strip()
    pg_lock_timeout_ms: int = int(os.getenv("PG_LOCK_TIMEOUT_MS", "2000"))
    pg_idle_in_tx_timeout_ms: int = int(os.getenv("PG_IDLE_IN_TX_TIMEOUT_MS", "10000"))
    pg_enforce_db_role: bool = os.getenv("PG_ENFORCE_DB_ROLE", "false").strip().lower() == "true"
    audit_store_raw_question: bool = os.getenv("AUDIT_STORE_RAW_QUESTION", "false").strip().lower() == "true"
    audit_retention_days: int = int(os.getenv("AUDIT_RETENTION_DAYS", "30"))
    escalation_webhook_url: str = os.getenv("ESCALATION_WEBHOOK_URL", "").strip()
    api_keys_json: dict[str, str] = field(default_factory=_load_api_keys_json)
    api_key_store_path: str = os.getenv(
        "API_KEY_STORE_PATH", str(BASE_DIR / "database" / "api_keys.json")
    ).strip()
    jwt_secret: str = os.getenv("JWT_SECRET", "").strip()
    jwt_audience: str = os.getenv("JWT_AUDIENCE", "yourit-db-agent").strip()
    jwt_max_ttl_s: int = int(os.getenv("JWT_MAX_TTL_SECONDS", "86400"))
    trusted_proxies: tuple[str, ...] = tuple(
        x.strip() for x in os.getenv("TRUSTED_PROXIES", "").split(",") if x.strip()
    )
    demo_mode: bool = os.getenv("DEMO_MODE", "").strip().lower() == "true"
    db_console_enabled: bool = os.getenv("DB_CONSOLE_ENABLED", "false").strip().lower() == "true"
    local_llm_enabled: bool = os.getenv("LOCAL_LLM_ENABLED", "false").strip().lower() == "true"
    local_llm_base_url: str = os.getenv("LOCAL_LLM_BASE_URL", "http://127.0.0.1:11434/v1").strip()
    local_llm_model: str = os.getenv("LOCAL_LLM_MODEL", "llama3.1:8b").strip()

    @property
    def active_backend(self) -> str:
        if self.db_backend:
            return self.db_backend
        return "postgres" if self.database_url.startswith("postgres") else "sqlite"


settings = Settings()


def validate_runtime_config(cfg: Settings | None = None) -> None:
    """Validate backend consistency and production security requirements."""
    c = cfg or settings
    if c.db_backend == "sqlite" and c.database_url:
        raise RuntimeError("Invalid config: DB_BACKEND=sqlite cannot be used with DATABASE_URL set.")
    if c.db_backend == "postgres" and not c.database_url:
        raise RuntimeError("Invalid config: DB_BACKEND=postgres requires DATABASE_URL.")
    if c.db_backend and c.db_backend not in ("sqlite", "postgres"):
        raise RuntimeError(f"Unsupported DB_BACKEND: '{c.db_backend}'.")

    if c.app_env == "production":
        if c.demo_mode:
            raise RuntimeError("Production startup refused: DEMO_MODE=true is forbidden in production.")
        if c.db_console_enabled:
            raise RuntimeError("Production startup refused: DB_CONSOLE_ENABLED=true is forbidden in production.")
        if not c.database_url.startswith("postgres"):
            raise RuntimeError("Production startup refused: DATABASE_URL (PostgreSQL) is required.")
        if len(c.jwt_secret) < 32:
            raise RuntimeError("Production startup refused: JWT_SECRET must be at least 32 characters.")
