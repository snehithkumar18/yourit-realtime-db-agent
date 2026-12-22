"""Unified database adapter interface (PostgreSQL production + SQLite local POC)."""

from __future__ import annotations

import asyncio
import hashlib
import sqlite3
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from src.config import Settings, settings
from src.governance import TenantPolicy, get_effective_blocked_columns, get_policy


class DatabaseAdapter(ABC):
    """Single active database backend for both schema introspection and query execution."""

    @property
    @abstractmethod
    def dialect(self) -> str:
        ...

    @property
    @abstractmethod
    def identity(self) -> str:
        ...

    @abstractmethod
    async def startup_check(self) -> None:
        ...

    @abstractmethod
    async def introspect(self, tenant_id: str) -> dict[str, list[str]]:
        ...

    @abstractmethod
    async def execute(self, sql: str, policy: TenantPolicy) -> list[dict[str, Any]]:
        ...

    @abstractmethod
    async def close(self) -> None:
        ...


def _filter_tables(
    raw_tables: dict[str, list[str]], policy: TenantPolicy
) -> dict[str, list[str]]:
    """Fail-closed policy filter shared by SQLite and PostgreSQL introspection."""
    effective_blocked = get_effective_blocked_columns(policy)
    required_scope = {k.lower() for k in policy.forced_filters}
    scoped: dict[str, list[str]] = {}
    for tbl in sorted(raw_tables):
        tlow = tbl.lower()
        if tlow in policy.blocked_tables:
            continue
        is_allowed = tlow in policy.allowed_tables or any(
            tlow.startswith(pref) for pref in policy.domain_prefixes
        )
        if not is_allowed:
            continue
        raw_cols = raw_tables[tbl]
        if not required_scope.issubset({c.lower() for c in raw_cols}):
            continue
        approved = policy.approved_columns.get(tlow)
        safe_cols = [
            c
            for c in raw_cols
            if c.lower() not in effective_blocked
            and (approved is None or c.lower() in approved)
        ]
        if safe_cols:
            scoped[tbl] = safe_cols
    return scoped


class SQLiteAdapter(DatabaseAdapter):
    """Local POC SQLite adapter with strict ?mode=ro and progress-handler query timeout."""

    def __init__(self, db_path: str, timeout_s: float, max_rows: int) -> None:
        self._db_path = str(db_path)
        self._timeout_s = timeout_s
        self._max_rows = max_rows
        self._id = "sqlite:" + hashlib.sha256(self._db_path.encode("utf-8")).hexdigest()[:12]

    @property
    def dialect(self) -> str:
        return "sqlite"

    @property
    def identity(self) -> str:
        return self._id

    async def startup_check(self) -> None:
        if not Path(self._db_path).exists():
            raise RuntimeError(f"SQLite database not found: {self._db_path}")

    def _introspect_sync(self, tenant_id: str) -> dict[str, list[str]]:
        policy = get_policy(tenant_id)
        path = Path(self._db_path)
        if not path.exists():
            return {}
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=self._timeout_s)
        try:
            tables = [
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            ]
            raw_tables: dict[str, list[str]] = {}
            for tbl in tables:
                cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{tbl}")').fetchall()]
                if cols:
                    raw_tables[tbl] = cols
            return _filter_tables(raw_tables, policy)
        finally:
            conn.close()

    async def introspect(self, tenant_id: str) -> dict[str, list[str]]:
        return await asyncio.to_thread(self._introspect_sync, tenant_id)

    def _execute_sync(self, sql: str) -> list[dict[str, Any]]:
        conn = sqlite3.connect(f"file:{self._db_path}?mode=ro", uri=True, timeout=self._timeout_s)
        conn.row_factory = sqlite3.Row
        deadline = time.monotonic() + self._timeout_s

        def _progress_cb() -> int:
            return 1 if time.monotonic() > deadline else 0

        conn.set_progress_handler(_progress_cb, 1000)
        try:
            cur = conn.execute(sql)
            rows = cur.fetchmany(self._max_rows + 1)
            return [dict(r) for r in rows[: self._max_rows]]
        finally:
            conn.set_progress_handler(None, 0)
            conn.close()

    async def execute(self, sql: str, policy: TenantPolicy) -> list[dict[str, Any]]:
        _ = policy
        return await asyncio.to_thread(self._execute_sync, sql)

    async def close(self) -> None:
        return None


class PostgresAdapter(DatabaseAdapter):
    """Production PostgreSQL adapter with asyncpg pool, RLS session vars, and timeouts."""

    def __init__(self, cfg: Settings) -> None:
        self._cfg = cfg
        self._pool: Any = None
        self._introspect_pool: Any = None
        self._id = "postgres:" + hashlib.sha256(cfg.database_url.encode("utf-8")).hexdigest()[:12]

    @property
    def dialect(self) -> str:
        return "postgres"

    @property
    def identity(self) -> str:
        return self._id

    async def _ensure_pools(self) -> None:
        import asyncpg

        if self._pool is None:
            self._pool = await asyncpg.create_pool(
                self._cfg.database_url,
                min_size=self._cfg.pg_pool_min_size,
                max_size=self._cfg.pg_pool_max_size,
                timeout=self._cfg.sql_timeout_s,
            )
        if self._cfg.pg_introspect_url and self._introspect_pool is None:
            self._introspect_pool = await asyncpg.create_pool(
                self._cfg.pg_introspect_url,
                min_size=1,
                max_size=3,
                timeout=self._cfg.sql_timeout_s,
            )

    async def startup_check(self) -> None:
        await self._ensure_pools()
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user"
            )
            if not row:
                raise RuntimeError("Could not verify current PostgreSQL role in pg_roles.")
            if row["rolsuper"] or row["rolbypassrls"]:
                raise RuntimeError(
                    "Security Violation: Agent PostgreSQL role must NOT have superuser or BYPASSRLS."
                )

    async def introspect(self, tenant_id: str) -> dict[str, list[str]]:
        policy = get_policy(tenant_id)
        await self._ensure_pools()
        pool = self._introspect_pool or self._pool
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT c.table_name, c.column_name
                FROM information_schema.columns c
                JOIN information_schema.tables t
                  ON c.table_schema = t.table_schema AND c.table_name = t.table_name
                WHERE c.table_schema = 'public' AND t.table_type IN ('BASE TABLE', 'VIEW')
                ORDER BY c.table_name, c.ordinal_position
                """
            )
        raw_tables: dict[str, list[str]] = {}
        for r in rows:
            raw_tables.setdefault(r["table_name"], []).append(r["column_name"])
        return _filter_tables(raw_tables, policy)

    async def execute(self, sql: str, policy: TenantPolicy) -> list[dict[str, Any]]:
        await self._ensure_pools()
        stmt_ms = int(self._cfg.sql_timeout_s * 1000)
        async with self._pool.acquire() as conn:
            async with conn.transaction(readonly=True):
                await conn.execute(f"SET LOCAL statement_timeout = {stmt_ms}")
                await conn.execute(f"SET LOCAL lock_timeout = {int(self._cfg.pg_lock_timeout_ms)}")
                await conn.execute(
                    f"SET LOCAL idle_in_transaction_session_timeout = {int(self._cfg.pg_idle_in_tx_timeout_ms)}"
                )
                tenant_val = policy.forced_filters.get("tenant_id") or policy.tenant_id
                await conn.execute("SELECT set_config('app.tenant_id', $1, true)", tenant_val)
                city_val = policy.forced_filters.get("city", "")
                await conn.execute("SELECT set_config('app.city', $1, true)", city_val)

                cur = await conn.cursor(sql)
                recs = await cur.fetch(self._cfg.max_rows_limit + 1)
                out: list[dict[str, Any]] = []
                for r in recs[: self._cfg.max_rows_limit]:
                    row_d = {}
                    for k, v in dict(r).items():
                        if v is None or isinstance(v, (str, int, float, bool)):
                            row_d[k] = v
                        else:
                            row_d[k] = str(v)
                    out.append(row_d)
                return out

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None
        if self._introspect_pool is not None:
            await self._introspect_pool.close()
            self._introspect_pool = None


def create_adapter(cfg: Settings | None = None) -> DatabaseAdapter:
    """Create the single active DatabaseAdapter from runtime settings."""
    c = cfg or settings
    if c.active_backend == "postgres":
        return PostgresAdapter(c)
    return SQLiteAdapter(c.db_path, c.sql_timeout_s, c.max_rows_limit)
