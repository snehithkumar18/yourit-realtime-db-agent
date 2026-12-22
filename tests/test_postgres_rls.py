"""PostgreSQL Row-Level Security (RLS), column-grant, and timeout integration tests."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import asyncpg
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import Settings
from src.db_adapter import PostgresAdapter
from src.pg_setup import seed_postgres_rls

ADMIN_DSN = os.getenv("TEST_POSTGRES_ADMIN_URL", "").strip()
AGENT_DSN = os.getenv("TEST_POSTGRES_AGENT_URL", "").strip()
REQUIRE_PG = os.getenv("CI_REQUIRE_POSTGRES", "").strip() == "1"


def test_postgres_rls_column_grants_and_timeout() -> None:
    if not ADMIN_DSN or not AGENT_DSN:
        if REQUIRE_PG:
            pytest.fail("CI_REQUIRE_POSTGRES=1 but TEST_POSTGRES_ADMIN_URL / TEST_POSTGRES_AGENT_URL are unset.")
        pytest.skip("Set TEST_POSTGRES_ADMIN_URL and TEST_POSTGRES_AGENT_URL to run PostgreSQL RLS tests.")
    asyncio.run(_run_pg_rls_suite())


async def _run_pg_rls_suite() -> None:
    await seed_postgres_rls(ADMIN_DSN, agent_password="agent_ro_pass")

    # 1. Superuser startup check must fail; agent_ro startup check must succeed
    admin_adapter = PostgresAdapter(Settings(database_url=ADMIN_DSN, db_backend="postgres"))
    with pytest.raises(RuntimeError, match="superuser or BYPASSRLS"):
        await admin_adapter.startup_check()
    await admin_adapter.close()

    agent_adapter = PostgresAdapter(Settings(database_url=AGENT_DSN, db_backend="postgres"))
    await agent_adapter.startup_check()
    schema = await agent_adapter.introspect("hospital_alpha")
    assert "patients" in schema and "full_name" not in schema["patients"]
    await agent_adapter.close()

    # 2. Direct agent_ro RLS test (no SQL guard involved)
    conn = await asyncpg.connect(AGENT_DSN)
    try:
        async with conn.transaction(readonly=True):
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", "hotels_corp")
            await conn.execute("SELECT set_config('app.city', $1, true)", "Chennai")
            rows = await conn.fetch("SELECT hotel_id, hotel_name, city FROM hotels")
            assert rows and all(r["city"] == "Chennai" for r in rows)

        # 3. Column grant test: SELECT full_name FROM patients must fail
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await conn.fetch("SELECT full_name FROM patients")

        # 4. Separate redactor_ro role can read PII columns for redaction (with RLS tenant_id set), while agent_ro cannot
        red_dsn = AGENT_DSN.replace("agent_ro:", "redactor_ro:")
        red_conn = await asyncpg.connect(red_dsn)
        try:
            async with red_conn.transaction(readonly=True):
                await red_conn.execute("SELECT set_config('app.tenant_id', $1, true)", "hospital_alpha")
                red_rows = await red_conn.fetch("SELECT full_name FROM patients WHERE tenant_id = 'hospital_alpha'")
                assert red_rows and any("Ananya" in r["full_name"] for r in red_rows)
        finally:
            await red_conn.close()

        # 5. Timeout test: pg_sleep(10) cancelled within statement_timeout
        async with conn.transaction(readonly=True):
            await conn.execute("SET LOCAL statement_timeout = 300")
            with pytest.raises(asyncpg.QueryCanceledError):
                await conn.fetch("SELECT pg_sleep(10)")
    finally:
        await conn.close()
