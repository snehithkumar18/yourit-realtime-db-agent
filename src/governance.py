"""Multi-tenant governance loaded and validated from config/policies.json."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Set, Tuple

from pydantic import BaseModel, Field, ValidationError

from src.config import BASE_DIR, settings

_SCHEMA_CACHE: Dict[Tuple[str, str], Tuple[float, Dict[str, List[str]]]] = {}
_SCHEMA_TTL_SECONDS = 5.0


def invalidate_schema_cache() -> None:
    """Clear live metadata cache (called after schema/DB mutations)."""
    _SCHEMA_CACHE.clear()


class _TenantPolicyModel(BaseModel):
    display_name: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    allowed_tables: List[str] = Field(..., min_length=1)
    domain_prefixes: List[str] = Field(default_factory=list)
    blocked_tables: List[str] = Field(default_factory=list)
    blocked_columns: List[str] = Field(default_factory=list)
    approved_columns: Dict[str, List[str]] = Field(default_factory=dict)
    restricted_keywords: List[str] = Field(default_factory=list)
    forced_filters: Dict[str, str] = Field(..., min_length=1)


class _PolicyConfigModel(BaseModel):
    global_blocked_columns: List[str] = Field(default_factory=list)
    sensitive_terms_global: List[str] = Field(default_factory=list)
    tenants: Dict[str, _TenantPolicyModel] = Field(..., min_length=1)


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
    approved_columns: Dict[str, Set[str]] = field(default_factory=dict)


def load_policy_config(
    config_path: str | Path | None = None,
) -> Tuple[Set[str], Tuple[str, ...], Dict[str, TenantPolicy]]:
    """Load and strictly validate tenant policies from JSON config file."""
    path = Path(config_path or os.getenv("POLICY_CONFIG_PATH") or (BASE_DIR / "config" / "policies.json"))
    if not path.exists():
        raise RuntimeError(f"Policy config file not found: {path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        parsed = _PolicyConfigModel.model_validate(raw)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise RuntimeError(f"Invalid policy config '{path}': {exc}") from exc

    global_blocked = {c.strip().lower() for c in parsed.global_blocked_columns if c.strip()}
    sensitive_terms = tuple(t.strip().lower() for t in parsed.sensitive_terms_global if t.strip())
    policies: Dict[str, TenantPolicy] = {}
    for tid, tm in parsed.tenants.items():
        if not tm.forced_filters:
            raise RuntimeError(f"TenantPolicy '{tid}' has empty forced_filters.")
        approved = {
            tbl.lower(): {c.strip().lower() for c in cols if c.strip()}
            for tbl, cols in tm.approved_columns.items()
        }
        policies[tid] = TenantPolicy(
            tenant_id=tid,
            display_name=tm.display_name,
            description=tm.description,
            allowed_tables={t.lower() for t in tm.allowed_tables},
            domain_prefixes=tuple(p.lower() for p in tm.domain_prefixes),
            blocked_tables={t.lower() for t in tm.blocked_tables},
            blocked_columns={c.lower() for c in tm.blocked_columns},
            restricted_keywords=tuple(k.lower() for k in tm.restricted_keywords),
            forced_filters=dict(tm.forced_filters),
            approved_columns=approved,
        )
    return global_blocked, sensitive_terms, policies


GLOBAL_BLOCKED_COLUMNS, SENSITIVE_TERMS_GLOBAL, TENANT_POLICIES = load_policy_config()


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
    """Introspect live SQLite tables/columns using approved_columns allowlist + blocked-column filter."""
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
            approved = policy.approved_columns.get(tlow)
            cols = [
                c
                for c in raw_cols
                if c.lower() not in effective_blocked
                and (approved is None or c.lower() in approved)
            ]
            if cols:
                scoped[tbl] = cols
        _SCHEMA_CACHE[cache_key] = (now, {k: list(v) for k, v in scoped.items()})
        return scoped
    finally:
        conn.close()
