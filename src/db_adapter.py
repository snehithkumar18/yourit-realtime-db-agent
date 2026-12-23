"""Unified database adapter interface (PostgreSQL production + SQLite local POC)."""

from __future__ import annotations

import asyncio
import hashlib
import re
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

    async def introspect_context(
        self, tenant_id: str, live_schema: dict[str, list[str]]
    ) -> str:
        """Return dynamic, zero-hardcoding column types, FK joins, and safe enum hints."""
        _ = (tenant_id, live_schema)
        return ""

    async def introspect_metadata_parts(
        self, tenant_id: str, live_schema: dict[str, list[str]]
    ) -> tuple[dict[tuple[str, str], str], list[tuple[str, str, str, str]], dict[tuple[str, str], list[str]]]:
        """Return (col_types, fks, enum_hints) for semantic dictionary sync and Top-K retrieval."""
        _ = (tenant_id, live_schema)
        return {}, [], {}

    async def introspect_pg_ids(
        self, live_schema: dict[str, list[str]]
    ) -> tuple[dict[str, int], dict[tuple[str, str], int]]:
        """Return (table_oids, col_attnums) for PostgreSQL OID/attnum rename tracking."""
        _ = live_schema
        return {}, {}

    @abstractmethod
    async def execute(self, sql: str, policy: TenantPolicy) -> list[dict[str, Any]]:
        ...

    @abstractmethod
    async def close(self) -> None:
        ...


_SAFE_HINT_COLS = {
    "status", "priority", "outcome", "injury_classification",
    "city", "state_province", "dept_name", "site_code", "room_type", "specialty",
}


def _format_enriched_schema(
    live_schema: dict[str, list[str]],
    col_types: dict[tuple[str, str], str],
    fks: list[tuple[str, str, str, str]],
    enum_hints: dict[tuple[str, str], list[str]],
) -> str:
    lines: list[str] = []
    for tbl, cols in live_schema.items():
        col_parts = []
        for c in cols:
            ctype = col_types.get((tbl.lower(), c.lower()), "")
            hint_vals = enum_hints.get((tbl.lower(), c.lower()))
            desc = f"{c}:{ctype}" if ctype else c
            if hint_vals:
                desc += f" [values: {', '.join(hint_vals)}]"
            col_parts.append(desc)
        lines.append(f"- {tbl}({', '.join(col_parts)})")
    if fks:
        fk_strs = [f"{st}.{sc} -> {tt}.{tc}" for st, sc, tt, tc in fks]
        lines.append("Foreign Keys: " + "; ".join(fk_strs))
    return "\n".join(lines)


def _filter_tables(
    raw_tables: dict[str, list[str]], policy: TenantPolicy
) -> dict[str, list[str]]:
    """Fail-closed policy filter shared by SQLite and PostgreSQL introspection."""
    effective_blocked = get_effective_blocked_columns(policy)
    required_scope = {
        k.lower()
        for k in policy.forced_filters
        if k.lower() not in ("establishment_id", "site_code")
    }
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

    def _introspect_context_sync(self, live_schema: dict[str, list[str]]) -> str:
        path = Path(self._db_path)
        if not path.exists() or not live_schema:
            return ""
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=self._timeout_s)
        try:
            col_types: dict[tuple[str, str], str] = {}
            fks: list[tuple[str, str, str, str]] = []
            enum_hints: dict[tuple[str, str], list[str]] = {}
            allowed_tbls = {t.lower(): t for t in live_schema}
            for tbl, cols in live_schema.items():
                for r in conn.execute(f'PRAGMA table_info("{tbl}")').fetchall():
                    col_types[(tbl.lower(), str(r[1]).lower())] = str(r[2] or "TEXT").lower()
                for fk in conn.execute(f'PRAGMA foreign_key_list("{tbl}")').fetchall():
                    target_tbl = str(fk[2] or "").lower()
                    if target_tbl in allowed_tbls and str(fk[3]).lower() in {c.lower() for c in cols}:
                        fks.append((tbl, str(fk[3]), allowed_tbls[target_tbl], str(fk[4])))
                for c in cols:
                    if c.lower() in _SAFE_HINT_COLS:
                        vals = [
                            str(x[0])
                            for x in conn.execute(
                                f'SELECT DISTINCT "{c}" FROM "{tbl}" WHERE "{c}" IS NOT NULL LIMIT 10'
                            ).fetchall()
                        ]
                        if 1 <= len(vals) <= 10:
                            enum_hints[(tbl.lower(), c.lower())] = sorted(vals)
            return _format_enriched_schema(live_schema, col_types, fks, enum_hints)
        finally:
            conn.close()

    async def introspect_context(
        self, tenant_id: str, live_schema: dict[str, list[str]]
    ) -> str:
        _ = tenant_id
        return await asyncio.to_thread(self._introspect_context_sync, live_schema)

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
                max_inactive_connection_lifetime=30.0,
            )
        if self._cfg.pg_introspect_url and self._introspect_pool is None:
            self._introspect_pool = await asyncpg.create_pool(
                self._cfg.pg_introspect_url,
                min_size=1,
                max_size=3,
                timeout=self._cfg.sql_timeout_s,
                max_inactive_connection_lifetime=30.0,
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

    async def introspect_context(
        self, tenant_id: str, live_schema: dict[str, list[str]]
    ) -> str:
        _ = tenant_id
        if not live_schema:
            return ""
        await self._ensure_pools()
        pool = self._introspect_pool or self._pool
        tbl_names = list(live_schema.keys())
        col_types: dict[tuple[str, str], str] = {}
        fks: list[tuple[str, str, str, str]] = []
        enum_hints: dict[tuple[str, str], list[str]] = {}
        async with pool.acquire() as conn:
            t_rows = await conn.fetch(
                """
                SELECT table_name, column_name, data_type
                FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = ANY($1::text[])
                """,
                tbl_names,
            )
            for r in t_rows:
                col_types[(r["table_name"].lower(), r["column_name"].lower())] = str(r["data_type"]).lower()

            fk_rows = await conn.fetch(
                """
                SELECT
                    tc.table_name AS src_table,
                    kcu.column_name AS src_col,
                    ccu.table_name AS tgt_table,
                    ccu.column_name AS tgt_col
                FROM information_schema.table_constraints AS tc
                JOIN information_schema.key_column_usage AS kcu
                  ON tc.constraint_name = kcu.constraint_name AND tc.table_schema = kcu.table_schema
                JOIN information_schema.constraint_column_usage AS ccu
                  ON ccu.constraint_name = tc.constraint_name AND ccu.table_schema = tc.table_schema
                WHERE tc.constraint_type = 'FOREIGN KEY'
                  AND tc.table_schema = 'public'
                  AND tc.table_name = ANY($1::text[])
                """,
                tbl_names,
            )
            allowed_set = {t.lower() for t in tbl_names}
            for r in fk_rows:
                if r["tgt_table"].lower() in allowed_set:
                    src_cols = {c.lower() for c in live_schema.get(r["src_table"], [])}
                    if r["src_col"].lower() in src_cols:
                        fks.append((r["src_table"], r["src_col"], r["tgt_table"], r["tgt_col"]))

            for tbl, cols in live_schema.items():
                for c in cols:
                    if c.lower() in _SAFE_HINT_COLS:
                        try:
                            v_rows = await conn.fetch(
                                f'SELECT DISTINCT "{c}" AS v FROM "{tbl}" WHERE "{c}" IS NOT NULL LIMIT 10'
                            )
                            vals = sorted(str(x["v"]) for x in v_rows)
                            if 1 <= len(vals) <= 10:
                                enum_hints[(tbl.lower(), c.lower())] = vals
                        except Exception:
                            pass
        return _format_enriched_schema(live_schema, col_types, fks, enum_hints)

    async def introspect_metadata_parts(
        self, tenant_id: str, live_schema: dict[str, list[str]]
    ) -> tuple[dict[tuple[str, str], str], list[tuple[str, str, str, str]], dict[tuple[str, str], list[str]]]:
        _ = tenant_id
        if not live_schema:
            return {}, [], {}
        await self._ensure_pools()
        pool = self._introspect_pool or self._pool
        tbl_names = list(live_schema.keys())
        col_types: dict[tuple[str, str], str] = {}
        fks: list[tuple[str, str, str, str]] = []
        enum_hints: dict[tuple[str, str], list[str]] = {}
        async with pool.acquire() as conn:
            t_rows = await conn.fetch(
                """
                SELECT table_name, column_name, data_type
                FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = ANY($1::text[])
                """,
                tbl_names,
            )
            for r in t_rows:
                col_types[(r["table_name"].lower(), r["column_name"].lower())] = str(r["data_type"]).lower()

            fk_rows = await conn.fetch(
                """
                SELECT
                    tc.table_name AS src_table,
                    kcu.column_name AS src_col,
                    ccu.table_name AS tgt_table,
                    ccu.column_name AS tgt_col
                FROM information_schema.table_constraints AS tc
                JOIN information_schema.key_column_usage AS kcu
                  ON tc.constraint_name = kcu.constraint_name AND tc.table_schema = kcu.table_schema
                JOIN information_schema.constraint_column_usage AS ccu
                  ON ccu.constraint_name = tc.constraint_name AND ccu.table_schema = tc.table_schema
                WHERE tc.constraint_type = 'FOREIGN KEY'
                  AND tc.table_schema = 'public'
                  AND tc.table_name = ANY($1::text[])
                """,
                tbl_names,
            )
            allowed_set = {t.lower() for t in tbl_names}
            for r in fk_rows:
                if r["tgt_table"].lower() in allowed_set:
                    src_cols = {c.lower() for c in live_schema.get(r["src_table"], [])}
                    if r["src_col"].lower() in src_cols:
                        fks.append((r["src_table"], r["src_col"], r["tgt_table"], r["tgt_col"]))

            for tbl, cols in live_schema.items():
                for c in cols:
                    if c.lower() in _SAFE_HINT_COLS:
                        try:
                            v_rows = await conn.fetch(
                                f'SELECT DISTINCT "{c}" AS v FROM "{tbl}" WHERE "{c}" IS NOT NULL LIMIT 10'
                            )
                            vals = sorted(str(x["v"]) for x in v_rows)
                            if 1 <= len(vals) <= 10:
                                enum_hints[(tbl.lower(), c.lower())] = vals
                        except Exception:
                            pass
        return col_types, fks, enum_hints

    async def introspect_pg_ids(
        self, live_schema: dict[str, list[str]]
    ) -> tuple[dict[str, int], dict[tuple[str, str], int]]:
        if not live_schema:
            return {}, {}
        await self._ensure_pools()
        pool = self._introspect_pool or self._pool
        tbl_names = list(live_schema.keys())
        table_oids: dict[str, int] = {}
        col_attnums: dict[tuple[str, str], int] = {}
        async with pool.acquire() as conn:
            t_rows = await conn.fetch(
                """
                SELECT c.relname, c.oid::bigint AS oid
                FROM pg_catalog.pg_class c
                JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public' AND c.relname = ANY($1::text[])
                """,
                tbl_names,
            )
            for r in t_rows:
                table_oids[str(r["relname"]).lower()] = int(r["oid"])

            a_rows = await conn.fetch(
                """
                SELECT c.relname, a.attname, a.attnum
                FROM pg_catalog.pg_attribute a
                JOIN pg_catalog.pg_class c ON c.oid = a.attrelid
                JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public'
                  AND c.relname = ANY($1::text[])
                  AND a.attnum > 0
                  AND NOT a.attisdropped
                """,
                tbl_names,
            )
            for r in a_rows:
                col_attnums[(str(r["relname"]).lower(), str(r["attname"]).lower())] = int(r["attnum"])
        return table_oids, col_attnums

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
                tenant_val = (
                    policy.forced_filters.get("tenant_id")
                    or ("osha_hr_admin" if policy.db_role == "osha_hr_admin_ro" else policy.tenant_id)
                )
                await conn.execute("SELECT set_config('app.tenant_id', $1, true)", tenant_val)
                city_val = policy.forced_filters.get("city", "")
                await conn.execute("SELECT set_config('app.city', $1, true)", city_val)
                est_val = policy.forced_filters.get("establishment_id", "")
                await conn.execute("SELECT set_config('app.establishment_id', $1, true)", est_val)
                if self._cfg.pg_enforce_db_role:
                    role_name = (policy.db_role or "").strip()
                    if not re.fullmatch(r"[a-z_][a-z0-9_]*", role_name):
                        raise PermissionError(f"Missing or invalid db_role for tenant '{policy.tenant_id}'.")
                    await conn.execute(f'SET LOCAL ROLE "{role_name}"')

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
