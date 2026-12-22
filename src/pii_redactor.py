"""Question-side PII redaction (in-memory DB dictionary + regex) and answer grounding verifier."""

from __future__ import annotations

import re
import sqlite3
import time
from typing import Any, Dict, List, Set, Tuple

from src.config import settings
from src.governance import get_policy

_PHONE_RE = re.compile(r"(?<!\w)(?:\+?\d[\d\-\s]{7,15}\d)(?!\w)")
_AADHAAR_RE = re.compile(r"(?:\b\d{4}[\s\-]?\d{4}[\s\-]?\d{4}\b|\bAADHAAR-[A-Z0-9\-]+\b)", re.IGNORECASE)

_STOP_CAP_WORDS: Set[str] = {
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
        self._terms_by_tenant: Dict[str, List[re.Pattern[str]]] = {}
        self._last_refresh: Dict[str, float] = {}

    def _load_terms_sqlite(self, tenant_id: str) -> List[str]:
        policy = get_policy(tenant_id)
        db_tenant = policy.forced_filters.get("tenant_id", tenant_id)
        terms: Set[str] = set()
        try:
            conn = sqlite3.connect(f"file:{settings.db_path}?mode=ro", uri=True, timeout=2.0)
        except Exception:
            return []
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
                    try:
                        rows = conn.execute(
                            f"SELECT DISTINCT {col} FROM {tbl} WHERE tenant_id = ?", (db_tenant,)
                        ).fetchall()
                        for (val,) in rows:
                            s = str(val or "").strip()
                            if len(s) >= 4:
                                terms.add(s)
                            # Also add individual name tokens >= 4 chars
                            for part in re.split(r"\s+", s):
                                if len(part) >= 4:
                                    terms.add(part)
                    except Exception:
                        continue
        finally:
            conn.close()
        return sorted(terms, key=len, reverse=True)

    def refresh_if_needed(self, tenant_id: str) -> None:
        now = time.monotonic()
        if (now - self._last_refresh.get(tenant_id, 0.0)) < self._ttl_s:
            return
        terms = self._load_terms_sqlite(tenant_id) if settings.active_backend == "sqlite" else []
        patterns = [re.compile(rf"(?<!\w){re.escape(t)}(?!\w)", re.IGNORECASE) for t in terms]
        self._terms_by_tenant[tenant_id] = patterns
        self._last_refresh[tenant_id] = now

    def redact(self, tenant_id: str, text: str) -> Tuple[str, int]:
        """Replace known DB PII terms and phone/Aadhaar patterns with [REDACTED]."""
        self.refresh_if_needed(tenant_id)
        count = 0
        out = text

        for rx in (_AADHAAR_RE, _PHONE_RE):
            out, n = rx.subn("[REDACTED]", out)
            count += n

        for pat in self._terms_by_tenant.get(tenant_id, []):
            out, n = pat.subn("[REDACTED]", out)
            count += n

        return out, count


def verify_and_ground_answer(
    answer: str, rows: List[Dict[str, Any]], question: str
) -> Tuple[str, bool]:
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


def _deterministic_template(rows: List[Dict[str, Any]]) -> str:
    if not rows:
        return "I checked the database, and no matching records were found in your authorized scope."
    parts = []
    for r in rows[:10]:
        kv = ", ".join(f"{k}: {v}" for k, v in r.items() if v is not None)
        if kv:
            parts.append(kv)
    return "Database results: " + "; ".join(parts) + "."
