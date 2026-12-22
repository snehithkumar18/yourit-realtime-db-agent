"""Question-side PII redaction (in-memory DB dictionary + regex) and answer grounding verifier."""

from __future__ import annotations

import asyncio
import re
import sqlite3
import time
from typing import Any

from src.config import settings
from src.governance import get_policy

_PHONE_RE = re.compile(r"(?<!\w)(?:\+?\d[\d\-\s]{7,15}\d)(?!\w)")
_AADHAAR_RE = re.compile(r"(?:\b\d{4}[\s\-]?\d{4}[\s\-]?\d{4}\b|\bAADHAAR-[A-Z0-9\-]+\b)", re.IGNORECASE)

_STOP_CAP_WORDS: set[str] = {
    "the", "in", "on", "at", "for", "and", "or", "there", "here", "this", "that",
    "these", "those", "are", "is", "was", "were", "has", "have", "had", "with",
    "from", "total", "available", "rooms", "hotel", "hotels", "department",
    "departments", "appointments", "scheduled", "completed", "confirmed",
    "checked", "database", "authorized", "scope", "matching", "records", "found",
    "no", "yes", "not", "recorded", "redacted",
}


class PIIRedactor:
    """In-memory tenant-scoped PII redactor refreshed every 10 minutes."""

    def __init__(self, refresh_ttl_s: float = 600.0) -> None:
        self._ttl_s = refresh_ttl_s
        self._terms_by_tenant: dict[str, list[re.Pattern[str]]] = {}
        self._last_refresh: dict[str, float] = {}

    def _load_terms_sqlite(self, tenant_id: str) -> list[str]:
        policy = get_policy(tenant_id)
        db_tenant = policy.forced_filters.get("tenant_id", tenant_id)
        terms: set[str] = set()
        conn = sqlite3.connect(f"file:{settings.db_path}?mode=ro", uri=True, timeout=2.0)
        try:
            queries = (
                ("patients", ("full_name", "parent_name", "phone")),
                ("hotel_bookings", ("guest_name",)),
            )
            existing = {
                r[0].lower()
                for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            for tbl, cols in queries:
                if tbl not in existing:
                    continue
                for col in cols:
                    rows = conn.execute(
                        f"SELECT DISTINCT {col} FROM {tbl} WHERE tenant_id = ?", (db_tenant,)
                    ).fetchall()
                    for (val,) in rows:
                        s = str(val or "").strip()
                        if len(s) >= 4:
                            terms.add(s)
                        for part in re.split(r"\s+", s):
                            if len(part) >= 4:
                                terms.add(part)
        finally:
            conn.close()
        return sorted(terms, key=len, reverse=True)

    async def _load_terms_postgres(self, tenant_id: str) -> list[str]:
        import asyncpg

        dsn = settings.pg_redactor_url
        if not dsn:
            raise RuntimeError("PG_REDACTOR_URL is required to load PII redaction terms on PostgreSQL.")
        policy = get_policy(tenant_id)
        db_tenant = policy.forced_filters.get("tenant_id", tenant_id)
        terms: set[str] = set()
        conn = await asyncpg.connect(dsn, timeout=settings.sql_timeout_s)
        try:
            async with conn.transaction(readonly=True):
                await conn.execute("SELECT set_config('app.tenant_id', $1, true)", db_tenant)
                await conn.execute(
                    "SELECT set_config('app.city', $1, true)", policy.forced_filters.get("city", "")
                )
                for tbl, cols in (("patients", ("full_name", "parent_name", "phone")), ("hotel_bookings", ("guest_name",))):
                    for col in cols:
                        rows = await conn.fetch(
                            f"SELECT DISTINCT {col} FROM {tbl} WHERE tenant_id = $1", db_tenant
                        )
                        for r in rows:
                            s = str(r[0] or "").strip()
                            if len(s) >= 4:
                                terms.add(s)
                            for part in re.split(r"\s+", s):
                                if len(part) >= 4:
                                    terms.add(part)
        finally:
            await conn.close()
        return sorted(terms, key=len, reverse=True)

    def refresh_if_needed(self, tenant_id: str) -> None:
        now = time.monotonic()
        if tenant_id in self._last_refresh and (now - self._last_refresh[tenant_id]) < self._ttl_s:
            return
        try:
            if settings.active_backend == "postgres":
                try:
                    asyncio.get_running_loop()
                    raise RuntimeError("Call arefresh_if_needed() inside an async event loop.")
                except RuntimeError as e:
                    if "arefresh_if_needed" in str(e):
                        raise
                    terms = asyncio.run(self._load_terms_postgres(tenant_id))
            else:
                terms = self._load_terms_sqlite(tenant_id)
        except Exception as exc:
            raise RuntimeError(f"Failed to load PII redaction terms; blocking LLM call: {exc}") from exc
        patterns = [re.compile(rf"(?<!\w){re.escape(t)}(?!\w)", re.IGNORECASE) for t in terms]
        self._terms_by_tenant[tenant_id] = patterns
        self._last_refresh[tenant_id] = now

    async def arefresh_if_needed(self, tenant_id: str) -> None:
        now = time.monotonic()
        if tenant_id in self._last_refresh and (now - self._last_refresh[tenant_id]) < self._ttl_s:
            return
        try:
            if settings.active_backend == "postgres":
                terms = await self._load_terms_postgres(tenant_id)
            else:
                terms = await asyncio.to_thread(self._load_terms_sqlite, tenant_id)
        except Exception as exc:
            raise RuntimeError(f"Failed to load PII redaction terms; blocking LLM call: {exc}") from exc
        patterns = [re.compile(rf"(?<!\w){re.escape(t)}(?!\w)", re.IGNORECASE) for t in terms]
        self._terms_by_tenant[tenant_id] = patterns
        self._last_refresh[tenant_id] = now

    def _apply_redaction(self, tenant_id: str, text: str) -> tuple[str, int]:
        count = 0
        out = text
        for rx in (_AADHAAR_RE, _PHONE_RE):
            out, n = rx.subn("[REDACTED]", out)
            count += n
        for pat in self._terms_by_tenant.get(tenant_id, []):
            out, n = pat.subn("[REDACTED]", out)
            count += n
        return out, count

    def redact(self, tenant_id: str, text: str) -> tuple[str, int]:
        """Replace known DB PII terms and phone/Aadhaar patterns with [REDACTED]."""
        self.refresh_if_needed(tenant_id)
        return self._apply_redaction(tenant_id, text)

    async def aredact(self, tenant_id: str, text: str) -> tuple[str, int]:
        """Async version for FastAPI/LangGraph event loop."""
        await self.arefresh_if_needed(tenant_id)
        return self._apply_redaction(tenant_id, text)


def verify_and_ground_answer(
    answer: str, rows: list[dict[str, Any]], question: str
) -> tuple[str, bool]:
    """
    Verify every number and capitalized name-like token in `answer` appears in `rows` or `question`.
    If anything is unsupported, discard the LLM answer and return a deterministic row template.
    """
    evidence_blob = (
        " ".join(str(v) for r in rows for v in r.values() if v is not None)
        + " "
        + question
    ).lower()

    nums = re.findall(r"\b\d+(?:\.\d+)?\b", answer)
    for num in nums:
        if num not in evidence_blob:
            return _deterministic_template(rows), True

    cap_tokens = re.findall(r"\b[A-Z][a-zA-Z]{2,}\b", answer)
    for tok in cap_tokens:
        low = tok.lower()
        if low in _STOP_CAP_WORDS:
            continue
        if low not in evidence_blob:
            return _deterministic_template(rows), True

    return answer, False


def _deterministic_template(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "I checked the database, and no matching records were found in your authorized scope."
    parts = []
    for r in rows[:10]:
        kv = ", ".join(f"{k}: {v}" for k, v in r.items() if v is not None)
        if kv:
            parts.append(kv)
    return "Database results: " + "; ".join(parts) + "."
