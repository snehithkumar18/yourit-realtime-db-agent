"""Tests proving orthogonal Site-Level (Austin vs Dallas) + Role-Level (Standard, Manager, HR) isolation."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.governance import get_policy  # noqa: E402
from src.sql_guard import validate_and_rewrite_sql  # noqa: E402

_AUSTIN_ID = "11111111-1111-1111-1111-111111111111"
_DALLAS_ID = "22222222-2222-2222-2222-222222222222"


def test_site_policies_inherit_roles_and_enforce_site_filters() -> None:
    aus_std = get_policy("austin_standard_user")
    aus_mgr = get_policy("austin_manager")
    aus_hr = get_policy("austin_hr_admin")
    dal_std = get_policy("dallas_standard_user")
    dal_mgr = get_policy("dallas_manager")
    dal_hr = get_policy("dallas_hr_admin")

    # Site forced filters
    assert aus_std.forced_filters["establishment_id"] == _AUSTIN_ID
    assert aus_std.forced_filters["site_code"] == "PLT-AUSTIN"
    assert dal_std.forced_filters["establishment_id"] == _DALLAS_ID
    assert dal_std.forced_filters["site_code"] == "WH-DALLAS"

    # Cross-site keywords blocked
    assert "dallas" in aus_std.restricted_keywords
    assert "dallas" in aus_mgr.restricted_keywords
    assert "dallas" in aus_hr.restricted_keywords
    assert "austin" in dal_std.restricted_keywords
    assert "austin" in dal_mgr.restricted_keywords
    assert "austin" in dal_hr.restricted_keywords

    # Role hierarchy preserved inside each site
    assert "employees" not in aus_std.allowed_tables
    assert "employees" not in aus_mgr.allowed_tables
    assert "budget_annual_usd" not in aus_std.approved_columns["departments"]
    assert "budget_annual_usd" in aus_mgr.approved_columns["departments"]
    assert "employees" in aus_hr.allowed_tables
    assert "privacy_case_registry" in aus_hr.allowed_tables
    assert "employee_compensation_payroll" not in aus_hr.allowed_tables
    assert "employee_medical_records" not in dal_hr.allowed_tables
    assert "witness_statements" not in dal_hr.allowed_tables


def test_sql_guard_injects_site_filters_on_parent_views_and_child_tables() -> None:
    aus_hr = get_policy("austin_hr_admin")
    dal_mgr = get_policy("dallas_manager")
    schema = {
        "establishments": ["id", "site_code", "name"],
        "departments": ["id", "establishment_id", "dept_name", "budget_annual_usd"],
        "osha_incidents": ["id", "establishment_id", "case_number", "injury_description"],
        "corrective_actions": ["id", "incident_id", "action_title", "status"],
        "privacy_case_registry": ["id", "incident_id", "confidential_case_number", "privacy_reason"],
        "v_osha_300_public": ["id", "site_code", "case_number", "sanitized_description"],
    }

    ok, sql_est, _ = validate_and_rewrite_sql("SELECT name FROM establishments", aus_hr, schema, dialect="postgres")
    assert ok and _AUSTIN_ID in sql_est and "id" in sql_est.lower()

    ok, sql_dept, _ = validate_and_rewrite_sql("SELECT dept_name, budget_annual_usd FROM departments", dal_mgr, schema, dialect="postgres")
    assert ok and _DALLAS_ID in sql_dept and "establishment_id" in sql_dept.lower()

    ok, sql_capa, _ = validate_and_rewrite_sql("SELECT action_title FROM corrective_actions", dal_mgr, schema, dialect="postgres")
    assert ok and _DALLAS_ID in sql_capa and "osha_incidents" in sql_capa.lower()

    ok, sql_priv, _ = validate_and_rewrite_sql("SELECT privacy_reason FROM privacy_case_registry", aus_hr, schema, dialect="postgres")
    assert ok and _AUSTIN_ID in sql_priv and "osha_incidents" in sql_priv.lower()

    ok, sql_view, _ = validate_and_rewrite_sql("SELECT case_number FROM v_osha_300_public", aus_hr, schema, dialect="postgres")
    assert ok and "PLT-AUSTIN" in sql_view and "site_code" in sql_view.lower()
