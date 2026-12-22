"""Phase 2 tests: SQLite progress-handler timeout, audit hashing, cache_hit logging, and prod guard."""

from __future__ import annotations

import asyncio
import sqlite3
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.audit_db import DBAuditLog
from src.config import Settings, validate_runtime_config
from src.db_adapter import SQLiteAdapter
from src.db_graph import RealtimeDBAgent, invalidate_query_cache
from src.governance import TENANT_POLICIES
from src.sql_guard import validate_and_rewrite_sql


def test_sqlite_progress_handler_timeout_and_row_cap(tmp_path: Path) -> None:
    dbp = tmp_path / "heavy.db"
    conn = sqlite3.connect(dbp)
    conn.execute("CREATE TABLE nums (n INTEGER)")
    conn.executemany("INSERT INTO nums VALUES (?)", [(i,) for i in range(100)])
    conn.commit()
    conn.close()

    # Row cap test
    adapter_cap = SQLiteAdapter(str(dbp), timeout_s=5.0, max_rows=10)
    rows = asyncio.run(adapter_cap.execute("SELECT n FROM nums", TENANT_POLICIES["chennai_hotels"]))
    assert len(rows) == 10

    # Heavy recursive CTE timeout test
    adapter_slow = SQLiteAdapter(str(dbp), timeout_s=0.05, max_rows=50)
    heavy_sql = (
        "WITH RECURSIVE r(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM r WHERE x < 10000000) "
        "SELECT SUM(x) FROM r"
    )
    with pytest.raises(sqlite3.OperationalError):
        asyncio.run(adapter_slow.execute(heavy_sql, TENANT_POLICIES["chennai_hotels"]))


def test_audit_hashes_question_and_logs_cache_hit(monkeypatch, tmp_path: Path) -> None:
    audit = DBAuditLog(str(tmp_path / "audit_priv.db"))
    secret_q = "Show patient Ananya Sharma details"
    audit.record_query("q_hash_1", "hospital_alpha", secret_q, "", "", "blocked", "PII", 0, 5.0)
    rows = audit.list_audits(limit=5, tenant_id="hospital_alpha")
    assert len(rows) == 1
    assert "Ananya Sharma" not in rows[0]["question"]
    assert rows[0]["question"].startswith("sha256:")

    # Cache hit creates a cache_hit audit row
    invalidate_query_cache()
    agent = RealtimeDBAgent()
    agent.audit = audit

    async def fake_graph(initial):
        return {
            **initial,
            "generated_sql": "SELECT COUNT(*) FROM hotels",
            "safe_sql": "SELECT COUNT(*) FROM hotels LIMIT 50",
            "rows": [{"COUNT(*)": 3}],
            "answer": "There are 3 hotels.",
            "status": "executed",
            "guardrail_reason": "Validated",
        }

    monkeypatch.setattr(agent.graph, "ainvoke", fake_graph)
    asyncio.run(agent.ask("chennai_hotels", "How many hotels?"))
    asyncio.run(agent.ask("chennai_hotels", "How many hotels?"))
    hotel_audits = audit.list_audits(limit=5, tenant_id="chennai_hotels")
    assert any(a["status"] == "cache_hit" for a in hotel_audits)


def test_production_startup_guard_rejects_bad_configs() -> None:
    with pytest.raises(RuntimeError, match="DEMO_MODE"):
        validate_runtime_config(
            Settings(app_env="production", demo_mode=True, db_console_enabled=False, database_url="postgresql://u:p@h/db", jwt_secret="x" * 32)
        )
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        validate_runtime_config(
            Settings(app_env="production", demo_mode=False, db_console_enabled=False, database_url="", jwt_secret="x" * 32)
        )
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        validate_runtime_config(
            Settings(app_env="production", demo_mode=False, db_console_enabled=False, database_url="postgresql://u:p@h/db", jwt_secret="short")
        )
    with pytest.raises(RuntimeError, match="DB_BACKEND=sqlite"):
        validate_runtime_config(
            Settings(db_backend="sqlite", database_url="postgresql://u:p@h/db")
        )


def test_postgres_dialect_sql_guard() -> None:
    policy = TENANT_POLICIES["chennai_hotels"]
    schema = {"hotels": ["hotel_id", "tenant_id", "hotel_name", "city"]}
    ok, rw, err = validate_and_rewrite_sql(
        "SELECT hotel_name FROM hotels WHERE city = 'Chennai'",
        policy,
        schema,
        dialect="postgres",
    )
    assert ok, err
    assert "hotels.tenant_id = 'hotels_corp'" in rw
    assert "hotels.city = 'Chennai'" in rw
