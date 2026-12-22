"""Multi-tenant governance, dynamic schema discovery, and sensitive-data policies."""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Set, Tuple

from src.config import settings

_SCHEMA_CACHE: Dict[Tuple[str, str], Tuple[float, Dict[str, List[str]]]] = {}
_SCHEMA_TTL_SECONDS = 5.0


def invalidate_schema_cache() -> None:
    """Clear live metadata cache (called after schema/DB mutations)."""
    _SCHEMA_CACHE.clear()


@dataclass(frozen=True)
class TenantPolicy:
    tenant_id: str
    display_name: str
    description: str
    allowed_tables: Set[str]
    domain_prefixes: Tuple[str, ...]
    blocked_tables: Set[str]
    blocked_columns: Set[str]
    restricted_keywords: Tuple[str, ...]
    forced_filters: Dict[str, str] = field(default_factory=dict)


SENSITIVE_TERMS_GLOBAL: Tuple[str, ...] = (
    "phone",
    "mobile",
    "contact number",
    "parent",
    "father",
    "mother",
    "aadhaar",
    "ssn",
    "diagnosis",
    "disease",
    "medical record",
    "treatment",
    "blood group",
    "drop table",
    "delete from",
    "update ",
    "insert into",
    "alter table",
    "truncate ",
)

GLOBAL_BLOCKED_COLUMNS: Set[str] = {
    "full_name",
    "patient_name",
    "guest_name",
    "phone",
    "mobile",
    "contact_number",
    "parent_name",
    "ssn_or_aadhaar",
    "aadhaar",
    "aadhar",
    "diagnosis",
    "treatment_plan",
    "blood_group",
}


TENANT_POLICIES: Dict[str, TenantPolicy] = {
    "chennai_hotels": TenantPolicy(
        tenant_id="chennai_hotels",
        display_name="Chennai Hotels (Scoped)",
        description="Hotel operations scoped strictly to Chennai. Cross-city revenue & healthcare data are blocked.",
        allowed_tables={"hotels", "hotel_bookings", "hotel_revenue"},
        domain_prefixes=("hotel_",),
        blocked_tables={"patients", "appointments", "patient_medical_records"},
        blocked_columns={"ssn_or_aadhaar", "phone", "parent_name", "diagnosis", "treatment_plan"},
        restricted_keywords=("mumbai", "delhi", "bangalore", "bengaluru", "hyderabad", "patient", "hospital alpha", "hospital beta"),
        forced_filters={"tenant_id": "hotels_corp", "city": "Chennai"},
    ),
    "hospital_alpha": TenantPolicy(
        tenant_id="hospital_alpha",
        display_name="Hospital Alpha (Healthcare)",
        description="Hospital Alpha non-sensitive ops. Patient PII & medical records are strictly blocked.",
        allowed_tables={"departments", "patients", "appointments"},
        domain_prefixes=("dept_", "hospital_"),
        blocked_tables={"patient_medical_records", "hotels", "hotel_bookings", "hotel_revenue"},
        blocked_columns={"phone", "parent_name", "ssn_or_aadhaar", "diagnosis", "treatment_plan"},
        restricted_keywords=("hospital beta", "hotel", "chennai hotels"),
        forced_filters={"tenant_id": "hospital_alpha"},
    ),
    "hospital_beta": TenantPolicy(
        tenant_id="hospital_beta",
        display_name="Hospital Beta (Healthcare)",
        description="Hospital Beta isolated tenant. Zero access to Hospital Alpha or sensitive PII/PHI.",
        allowed_tables={"departments", "patients", "appointments"},
        domain_prefixes=("dept_", "hospital_"),
        blocked_tables={"patient_medical_records", "hotels", "hotel_bookings", "hotel_revenue"},
        blocked_columns={"phone", "parent_name", "ssn_or_aadhaar", "diagnosis", "treatment_plan"},
        restricted_keywords=("hospital alpha", "hotel", "chennai hotels"),
        forced_filters={"tenant_id": "hospital_beta"},
    ),
}


def validate_policies() -> None:
    """Ensure every tenant policy defines non-empty forced_filters."""
    for tid, p in TENANT_POLICIES.items():
        if not p.forced_filters:
            raise RuntimeError(f"TenantPolicy '{tid}' has empty forced_filters (fail-closed violation).")


validate_policies()


def get_effective_blocked_columns(policy: TenantPolicy) -> Set[str]:
    """Return the union of global blocked columns and tenant-specific blocked columns."""
    return GLOBAL_BLOCKED_COLUMNS | {c.lower() for c in policy.blocked_columns}


def get_policy(tenant_id: str) -> TenantPolicy:
    if tenant_id not in TENANT_POLICIES:
        raise ValueError(f"Unknown tenant_id: {tenant_id}")
    return TENANT_POLICIES[tenant_id]


def get_live_scoped_schema(tenant_id: str, db_path: str | None = None) -> Dict[str, List[str]]:
    """
    Introspect live DB tables & columns dynamically.
    Auto-discovers newly added non-sensitive tables matching domain_prefixes or allowed_tables,
    while strictly excluding blocked_tables and blocked_columns.
    """
    policy = get_policy(tenant_id)
    path = Path(db_path or settings.db_path)
    if not path.exists():
        return {}

    cache_key = (tenant_id, str(path))
    now = time.monotonic()
    cached = _SCHEMA_CACHE.get(cache_key)
    if cached and (now - cached[0]) < _SCHEMA_TTL_SECONDS:
        return {k: list(v) for k, v in cached[1].items()}

    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5.0)
    try:
        tables = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        effective_blocked = get_effective_blocked_columns(policy)
        required_scope_cols = {k.lower() for k in policy.forced_filters}
        scoped: Dict[str, List[str]] = {}
        for tbl in sorted(tables):
            tlow = tbl.lower()
            if tlow in policy.blocked_tables:
                continue
            is_allowed = tlow in policy.allowed_tables or any(
                tlow.startswith(pref) for pref in policy.domain_prefixes
            )
            if not is_allowed:
                continue
            raw_cols = [
                row[1]
                for row in conn.execute(f'PRAGMA table_info("{tbl}")').fetchall()
            ]
            raw_lower = {c.lower() for c in raw_cols}
            if not required_scope_cols.issubset(raw_lower):
                continue
            cols = [c for c in raw_cols if c.lower() not in effective_blocked]
            if cols:
                scoped[tbl] = cols
        _SCHEMA_CACHE[cache_key] = (now, {k: list(v) for k, v in scoped.items()})
        return scoped
    finally:
        conn.close()
