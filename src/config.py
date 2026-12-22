"""Configuration for YourIT Real-Time Multi-Tenant Database Agent."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
# Load .env from Project 2 or fallback to Project 1's .env for shared LLM keys
if (BASE_DIR / ".env").exists():
    load_dotenv(BASE_DIR / ".env")
else:
    load_dotenv(BASE_DIR.parent / "sales-outreach-automation-langgraph" / ".env")


def _load_api_keys_json() -> Dict[str, str]:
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
    api_keys_json: Dict[str, str] = field(default_factory=_load_api_keys_json)
    jwt_secret: str = os.getenv("JWT_SECRET", "").strip()
    jwt_audience: str = os.getenv("JWT_AUDIENCE", "yourit-db-agent").strip()
    demo_mode: bool = os.getenv("DEMO_MODE", "").strip().lower() == "true"


settings = Settings()
