"""Multi-tenant governance loaded and validated from config/policies.json."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError, model_validator

from src.config import BASE_DIR, settings

_SCHEMA_CACHE: dict[tuple[str, str], tuple[float, dict[str, list[str]]]] = {}
_SCHEMA_TTL_SECONDS = 5.0


def invalidate_schema_cache() -> None:
    """Clear live metadata cache (called after schema/DB mutations)."""
    _SCHEMA_CACHE.clear()


class _TenantPolicyModel(BaseModel):
    display_name: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    scope_mode: str = Field(default="tenant_rows")
    allowed_tables: list[str] = Field(..., min_length=1)
    domain_prefixes: list[str] = Field(default_factory=list)
    blocked_tables: list[str] = Field(default_factory=list)
    blocked_columns: list[str] = Field(default_factory=list)
    exempt_global_blocked: list[str] = Field(default_factory=list)
    approved_columns: dict[str, list[str]] = Field(default_factory=dict)
    masked_columns: dict[str, str] = Field(default_factory=dict)
    redacted_columns: list[str] = Field(default_factory=list)
    restricted_keywords: list[str] = Field(default_factory=list)
    forced_filters: dict[str, str] = Field(default_factory=dict)
    db_role: str = Field(default="")

    @model_validator(mode="after")
    def _validate_scope_mode(self) -> "_TenantPolicyModel":
        if self.scope_mode not in ("tenant_rows", "role_tables"):
            raise ValueError(f"Invalid scope_mode '{self.scope_mode}'.")
        if self.scope_mode == "tenant_rows" and not self.forced_filters:
            raise ValueError("tenant_rows policy must define non-empty forced_filters.")
        if self.scope_mode == "role_tables" and self.domain_prefixes:
            raise ValueError("role_tables policy cannot use domain_prefixes.")
        return self


class _PolicyConfigModel(BaseModel):
    global_blocked_columns: list[str] = Field(default_factory=list)
    sensitive_terms_global: list[str] = Field(default_factory=list)
    tenants: dict[str, _TenantPolicyModel] = Field(..., min_length=1)


@dataclass(frozen=True)
class TenantPolicy:
    tenant_id: str
    display_name: str
    description: str
    allowed_tables: set[str]
    domain_prefixes: tuple[str, ...]
    blocked_tables: set[str]
    blocked_columns: set[str]
    restricted_keywords: tuple[str, ...]
    forced_filters: dict[str, str] = field(default_factory=dict)
    approved_columns: dict[str, set[str]] = field(default_factory=dict)
    scope_mode: str = "tenant_rows"
    exempt_global_blocked: set[str] = field(default_factory=set)
    masked_columns: dict[str, str] = field(default_factory=dict)
    redacted_columns: set[str] = field(default_factory=set)
    db_role: str = ""


def load_policy_config(
    config_path: str | Path | None = None,
) -> tuple[set[str], tuple[str, ...], dict[str, TenantPolicy]]:
    """Load and strictly validate tenant policies from JSON config file."""
    path = Path(config_path or os.getenv("POLICY_CONFIG_PATH") or (BASE_DIR / "config" / "policies.json"))
    if not path.exists():
        raise RuntimeError(f"Policy config file not found: {path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        tenants_raw = raw.get("tenants") or {}
        for tid, tcfg in list(tenants_raw.items()):
            parent_id = (tcfg.get("inherits") or "").strip()
            if parent_id:
                parent = tenants_raw.get(parent_id)
                if not parent:
                    raise ValueError(f"Tenant '{tid}' inherits unknown parent '{parent_id}'.")
                merged = dict(parent)
                merged_kw = list(
                    dict.fromkeys([*(parent.get("restricted_keywords") or []), *(tcfg.get("restricted_keywords") or [])])
                )
                merged_ff = {**(parent.get("forced_filters") or {}), **(tcfg.get("forced_filters") or {})}
                for k, v in tcfg.items():
                    if k not in ("inherits", "restricted_keywords", "forced_filters"):
                        merged[k] = v
                merged["restricted_keywords"] = merged_kw
                merged["forced_filters"] = merged_ff
                tenants_raw[tid] = merged
        parsed = _PolicyConfigModel.model_validate(raw)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise RuntimeError(f"Invalid policy config '{path}': {exc}") from exc

    global_blocked = {c.strip().lower() for c in parsed.global_blocked_columns if c.strip()}
    sensitive_terms = tuple(t.strip().lower() for t in parsed.sensitive_terms_global if t.strip())
    policies: dict[str, TenantPolicy] = {}
    for tid, tm in parsed.tenants.items():
        if tm.scope_mode not in ("tenant_rows", "role_tables"):
            raise RuntimeError(f"TenantPolicy '{tid}' has invalid scope_mode '{tm.scope_mode}'.")
        if tm.scope_mode == "tenant_rows" and not tm.forced_filters:
            raise RuntimeError(f"TenantPolicy '{tid}' has empty forced_filters.")
        if tm.scope_mode == "role_tables" and tm.domain_prefixes:
            raise RuntimeError(f"TenantPolicy '{tid}' cannot use domain_prefixes in role_tables mode.")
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
            scope_mode=tm.scope_mode,
            exempt_global_blocked={c.strip().lower() for c in tm.exempt_global_blocked if c.strip()},
            masked_columns={k.strip().lower(): v.strip().lower() for k, v in tm.masked_columns.items() if k.strip()},
            redacted_columns={c.strip().lower() for c in tm.redacted_columns if c.strip()},
            db_role=tm.db_role.strip(),
        )
    return global_blocked, sensitive_terms, policies


GLOBAL_BLOCKED_COLUMNS, SENSITIVE_TERMS_GLOBAL, TENANT_POLICIES = load_policy_config()


def validate_policies() -> None:
    """Ensure every tenant_rows policy defines non-empty forced_filters."""
    for tid, p in TENANT_POLICIES.items():
        if p.scope_mode == "tenant_rows" and not p.forced_filters:
            raise RuntimeError(f"TenantPolicy '{tid}' has empty forced_filters (fail-closed violation).")


validate_policies()


def get_effective_blocked_columns(policy: TenantPolicy) -> set[str]:
    """Return the union of global blocked columns (minus role exemptions) and tenant-specific blocked columns."""
    return (GLOBAL_BLOCKED_COLUMNS - policy.exempt_global_blocked) | {c.lower() for c in policy.blocked_columns}


def get_policy(tenant_id: str) -> TenantPolicy:
    if tenant_id not in TENANT_POLICIES:
        raise ValueError(f"Unknown tenant_id: {tenant_id}")
    return TENANT_POLICIES[tenant_id]


def get_live_scoped_schema(tenant_id: str, db_path: str | None = None) -> dict[str, list[str]]:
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
        scoped: dict[str, list[str]] = {}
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
