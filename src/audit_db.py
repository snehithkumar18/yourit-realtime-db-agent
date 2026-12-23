"""SQLite security & telemetry audit database for the Real-Time DB Agent."""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src.config import settings


class DBAuditLog:
    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = Path(db_path or settings.audit_db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS query_audits (
                    query_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    tenant_id TEXT NOT NULL,
                    question TEXT NOT NULL,
                    generated_sql TEXT DEFAULT '',
                    safe_sql TEXT DEFAULT '',
                    status TEXT NOT NULL,
                    guardrail_reason TEXT DEFAULT '',
                    row_count INTEGER NOT NULL DEFAULT 0,
                    duration_ms REAL NOT NULL DEFAULT 0,
                    total_tokens INTEGER NOT NULL DEFAULT 0,
                    gemini_cost_usd REAL,
                    groq_cost_usd REAL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS telemetry_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    query_id TEXT NOT NULL,
                    ts TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    provider TEXT NOT NULL DEFAULT '',
                    model TEXT NOT NULL DEFAULT '',
                    duration_ms REAL NOT NULL DEFAULT 0,
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    tokens_per_sec REAL NOT NULL DEFAULT 0,
                    estimated_cost_usd REAL NOT NULL DEFAULT 0,
                    detail TEXT NOT NULL DEFAULT ''
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS escalations (
                    escalation_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    tenant_id TEXT NOT NULL,
                    query_id TEXT NOT NULL,
                    question_hash TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'open'
                )
                """
            )

    def log_telemetry(
        self,
        query_id: str,
        stage: str,
        provider: str = "",
        model: str = "",
        duration_ms: float = 0.0,
        input_tokens: int = 0,
        output_tokens: int = 0,
        tokens_per_sec: float = 0.0,
        estimated_cost_usd: float = 0.0,
        detail: str = "",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO telemetry_events (
                    query_id, ts, stage, provider, model, duration_ms,
                    input_tokens, output_tokens, tokens_per_sec,
                    estimated_cost_usd, detail
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    query_id,
                    datetime.now(timezone.utc).isoformat(),
                    stage,
                    provider,
                    model,
                    round(duration_ms, 2),
                    input_tokens,
                    output_tokens,
                    round(tokens_per_sec, 1),
                    round(estimated_cost_usd, 6),
                    detail[:400],
                ),
            )

    def record_query(
        self,
        query_id: str,
        tenant_id: str,
        question: str,
        generated_sql: str,
        safe_sql: str,
        status: str,
        guardrail_reason: str,
        row_count: int,
        duration_ms: float,
    ) -> None:
        with self._connect() as conn:
            agg = conn.execute(
                """
                SELECT provider, COALESCE(SUM(input_tokens + output_tokens), 0), COALESCE(SUM(estimated_cost_usd), 0)
                FROM telemetry_events WHERE query_id = ? AND provider IN ('gemini', 'groq', 'local')
                GROUP BY provider
                """,
                (query_id,),
            ).fetchall()
            by_p = {r[0]: (int(r[1]), float(r[2])) for r in agg}
            total_tok = sum(v[0] for v in by_p.values())
            gem_cost = by_p["gemini"][1] if "gemini" in by_p else None
            groq_cost = by_p["groq"][1] if "groq" in by_p else None

            tel_dur_row = conn.execute(
                "SELECT COALESCE(SUM(duration_ms), 0) FROM telemetry_events WHERE query_id = ?",
                (query_id,),
            ).fetchone()
            tel_dur = float(tel_dur_row[0]) if tel_dur_row and tel_dur_row[0] else 0.0
            final_duration_ms = tel_dur if tel_dur > 0 else duration_ms

            stored_q = (
                question
                if settings.audit_store_raw_question
                else f"sha256:{hashlib.sha256(question.encode('utf-8')).hexdigest()[:16]} (len={len(question)})"
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO query_audits (
                    query_id, created_at, tenant_id, question, generated_sql,
                    safe_sql, status, guardrail_reason, row_count,
                    duration_ms, total_tokens, gemini_cost_usd, groq_cost_usd
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    query_id,
                    datetime.now(timezone.utc).isoformat(),
                    tenant_id,
                    stored_q,
                    generated_sql,
                    safe_sql,
                    status,
                    guardrail_reason,
                    row_count,
                    round(final_duration_ms, 2),
                    total_tok,
                    gem_cost,
                    groq_cost,
                ),
            )

    def get_daily_tokens_used(self, tenant_id: str) -> int:
        """Return total LLM tokens consumed today (UTC) by a tenant."""
        day_prefix = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(total_tokens), 0) FROM query_audits WHERE tenant_id = ? AND created_at LIKE ?",
                (tenant_id, f"{day_prefix}%"),
            ).fetchone()
            return int(row[0] if row else 0)

    def purge_old_audits(self, retention_days: int | None = None) -> int:
        """Delete audit & telemetry rows older than retention_days."""
        days = retention_days if retention_days is not None else settings.audit_retention_days
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM query_audits WHERE created_at < ?", (cutoff,))
            conn.execute("DELETE FROM telemetry_events WHERE ts < ?", (cutoff,))
            return cur.rowcount

    def record_escalation(
        self,
        escalation_id: str,
        tenant_id: str,
        query_id: str,
        question: str,
        reason: str,
        status: str = "open",
    ) -> bool:
        """Persist an out-of-scope escalation without raw PII. Returns True only on success."""
        q_hash = f"sha256:{hashlib.sha256(question.encode('utf-8')).hexdigest()[:16]}"
        try:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO escalations (
                        escalation_id, created_at, tenant_id, query_id, question_hash, reason, status
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        escalation_id,
                        datetime.now(timezone.utc).isoformat(),
                        tenant_id,
                        query_id,
                        q_hash,
                        reason[:240],
                        status,
                    ),
                )
            return True
        except Exception:
            return False

    def list_escalations(self, tenant_id: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if tenant_id:
                cur = conn.execute(
                    "SELECT * FROM escalations WHERE tenant_id = ? ORDER BY created_at DESC LIMIT ?",
                    (tenant_id, limit),
                )
            else:
                cur = conn.execute(
                    "SELECT * FROM escalations ORDER BY created_at DESC LIMIT ?", (limit,)
                )
            return [dict(r) for r in cur.fetchall()]

    def get_query_telemetry(self, query_id: str, tenant_id: str) -> list[dict[str, Any]] | None:
        """Return ordered stage telemetry for a query only if it belongs to tenant_id."""
        with self._connect() as conn:
            owner = conn.execute(
                "SELECT 1 FROM query_audits WHERE query_id = ? AND tenant_id = ?",
                (query_id, tenant_id),
            ).fetchone()
            if not owner:
                return None
            cur = conn.execute(
                "SELECT stage, provider, model, duration_ms, input_tokens, output_tokens, tokens_per_sec, estimated_cost_usd, detail FROM telemetry_events WHERE query_id = ? ORDER BY id ASC",
                (query_id,),
            )
            return [dict(r) for r in cur.fetchall()]

    def list_audits(self, limit: int = 30, tenant_id: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if tenant_id:
                cur = conn.execute(
                    "SELECT * FROM query_audits WHERE tenant_id = ? ORDER BY created_at DESC LIMIT ?",
                    (tenant_id, limit),
                )
            else:
                cur = conn.execute(
                    "SELECT * FROM query_audits ORDER BY created_at DESC LIMIT ?", (limit,)
                )
            items = []
            for r in cur.fetchall():
                d = dict(r)
                all_tels = conn.execute(
                    "SELECT provider, model, COALESCE(duration_ms, 0), COALESCE(input_tokens, 0) + COALESCE(output_tokens, 0), COALESCE(estimated_cost_usd, 0) FROM telemetry_events WHERE query_id = ? ORDER BY id ASC",
                    (d["query_id"],),
                ).fetchall()
                if all_tels:
                    d["duration_ms"] = round(sum(float(x[2]) for x in all_tels), 2)
                    d["total_tokens"] = int(sum(int(x[3]) for x in all_tels))
                    gem_rows = [float(x[4]) for x in all_tels if x[0] == "gemini"]
                    groq_rows = [float(x[4]) for x in all_tels if x[0] == "groq"]
                    d["gemini_cost_usd"] = round(sum(gem_rows), 6) if gem_rows else None
                    d["groq_cost_usd"] = round(sum(groq_rows), 6) if groq_rows else None
                    llm_tels = [x for x in all_tels if x[0] in ("gemini", "groq", "local")]
                    if llm_tels:
                        d["model_used"] = f"{llm_tels[0][0]}:{llm_tels[0][1]}" if llm_tels[0][1] else str(llm_tels[0][0])
                        d["llm_duration_ms"] = round(sum(float(x[2]) for x in llm_tels), 2)
                    else:
                        d["model_used"] = None
                        d["llm_duration_ms"] = 0.0
                else:
                    d["model_used"] = None
                    d["llm_duration_ms"] = 0.0
                items.append(d)
            return items
