"""Regression tests for all 5 Auditor security fixes."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.governance import get_policy  # noqa: E402
from src.pii_redactor import PIIRedactor  # noqa: E402
from src.sql_guard import extract_result_source_columns, validate_and_rewrite_sql  # noqa: E402


# --- Fix 1: Mask SSNs & redact free text by SOURCE column; reject functions on sensitive columns ---

def test_reject_functions_on_sensitive_columns() -> None:
    hr_policy = get_policy("osha_hr_admin")
    std_policy = get_policy("osha_standard_user")
    hr_schema = {
        "employees": ["id", "employee_code", "full_name", "ssn_encrypted_or_raw"],
    }
    std_schema = {
        "osha_incidents": ["id", "case_number", "injury_description"],
    }

    for bad_sql in (
        "SELECT substr(ssn_encrypted_or_raw, 1, 6) AS ssn_part FROM employees",
        "SELECT lower(ssn_encrypted_or_raw) AS s FROM employees",
        "SELECT concat(ssn_encrypted_or_raw, '-x') AS s FROM employees",
    ):
        ok, _, reason = validate_and_rewrite_sql(bad_sql, hr_policy, hr_schema, dialect="postgres")
        assert not ok, f"Expected function on sensitive column to be blocked: {bad_sql}"
        assert "not permitted on sensitive column" in reason

    for bad_std_sql in (
        "SELECT substr(injury_description, 1, 50) AS d FROM osha_incidents",
        "SELECT lower(injury_description) AS d FROM osha_incidents",
    ):
        ok, _, reason = validate_and_rewrite_sql(bad_std_sql, std_policy, std_schema, dialect="postgres")
        assert not ok, f"Expected function on injury_description to be blocked: {bad_std_sql}"
        assert "not permitted on sensitive column" in reason


def test_mask_and_redact_by_source_column_with_aliases_subqueries_and_joins() -> None:
    hr_policy = get_policy("osha_hr_admin")
    std_policy = get_policy("osha_standard_user")
    redactor = PIIRedactor()

    # 1. Direct alias
    sql_alias = "SELECT e.ssn_encrypted_or_raw AS x FROM employees AS e"
    smap = extract_result_source_columns(sql_alias, dialect="postgres")
    assert smap["x"] == "ssn_encrypted_or_raw"
    out = redactor.redact_rows(hr_policy, [{"x": "000-98-7654"}], source_map=smap)
    assert out == [{"x": "***-**-7654"}]

    # 2. Subquery alias
    sql_sub = "SELECT sub.s AS z FROM (SELECT ssn_encrypted_or_raw AS s FROM employees) AS sub"
    smap_sub = extract_result_source_columns(sql_sub, dialect="postgres")
    assert smap_sub["z"] == "ssn_encrypted_or_raw"
    out_sub = redactor.redact_rows(hr_policy, [{"z": "000-12-3456"}], source_map=smap_sub)
    assert out_sub == [{"z": "***-**-3456"}]

    # 3. Join + alias on free-text redacted column
    sql_join = (
        "SELECT o.injury_description AS note_txt "
        "FROM osha_incidents AS o JOIN establishments AS e ON o.establishment_id = e.id"
    )
    smap_join = extract_result_source_columns(sql_join, dialect="postgres")
    assert smap_join["note_txt"] == "injury_description"
    out_join = redactor.redact_rows(
        std_policy,
        [{"note_txt": "Employee phone 512-555-0192 sprained ankle"}],
        source_map=smap_join,
    )
    assert "[REDACTED_PHONE]" in out_join[0]["note_txt"]
    assert "512-555-0192" not in out_join[0]["note_txt"]


# --- Fix 2: Remove employees.full_name and any employee PII from osha_manager ---

def test_osha_manager_has_no_employee_pii() -> None:
    mgr = get_policy("osha_manager")
    assert "employees" not in mgr.allowed_tables
    assert "employees" in mgr.blocked_tables
    assert "employees" not in mgr.approved_columns
    assert "full_name" not in mgr.exempt_global_blocked
    assert "full_name" in mgr.blocked_columns
    assert "departments" in mgr.allowed_tables
    assert "budget_annual_usd" in mgr.approved_columns["departments"]


# --- Fix 3: Limit osha_hr_admin to employees (masked SSN) & privacy_case_registry ---

def test_osha_hr_admin_least_privilege_scope() -> None:
    hr = get_policy("osha_hr_admin")
    assert "employees" in hr.allowed_tables
    assert "privacy_case_registry" in hr.allowed_tables
    for forbidden in ("employee_compensation_payroll", "employee_medical_records", "witness_statements"):
        assert forbidden not in hr.allowed_tables
        assert forbidden in hr.blocked_tables
        assert forbidden not in hr.approved_columns


# --- Fix 4: Supabase SQL hardening script & optional live PostgreSQL OSHA test ---

def test_supabase_rls_hardening_sql_exists_and_has_required_controls() -> None:
    sql_path = Path(__file__).resolve().parent.parent / "supabase_rls_hardening.sql"
    assert sql_path.exists()
    txt = sql_path.read_text(encoding="utf-8")
    assert "REVOKE ALL ON ALL TABLES IN SCHEMA public FROM anon, authenticated, PUBLIC" in txt
    assert "security_invoker = true" in txt
    assert "ENABLE ROW LEVEL SECURITY" in txt
    assert "osha_standard_ro" in txt and "osha_manager_ro" in txt and "osha_hr_admin_ro" in txt


def test_postgres_osha_rls_when_configured() -> None:
    dsn = os.getenv("TEST_POSTGRES_ADMIN_URL", "").strip()
    if not dsn:
        pytest.skip("Set TEST_POSTGRES_ADMIN_URL to run PostgreSQL OSHA hardening tests.")
    import asyncpg

    async def _check() -> None:
        conn = await asyncpg.connect(dsn)
        try:
            sql_text = (Path(__file__).resolve().parent.parent / "supabase_rls_hardening.sql").read_text(encoding="utf-8")
            await conn.execute(sql_text)
        finally:
            await conn.close()

    asyncio.run(_check())


# --- Fix 5: DB_CONSOLE_ENABLED=false and reference_repo/ removed ---

def test_db_console_disabled_and_no_reference_repo() -> None:
    root = Path(__file__).resolve().parent.parent
    assert not (root / "reference_repo").exists(), "reference_repo/ must be removed from delivery"
    env_example = (root / ".env.example").read_text(encoding="utf-8")
    assert "DB_CONSOLE_ENABLED=false" in env_example


def test_each_osha_role_maps_to_least_privilege_db_role() -> None:
    assert get_policy("osha_standard_user").db_role == "osha_standard_ro"
    assert get_policy("osha_manager").db_role == "osha_manager_ro"
    assert get_policy("osha_hr_admin").db_role == "osha_hr_admin_ro"
