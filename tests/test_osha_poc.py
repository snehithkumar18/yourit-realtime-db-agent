"""Deterministic tests for the 6-table OSHA Tracker POC (standard_user vs hr_admin)."""

from __future__ import annotations

from pathlib import Path

from src.governance import get_live_scoped_schema, get_policy
from src.osha_setup import init_osha_sqlite_db
from src.pii_redactor import PIIRedactor
from src.sql_guard import validate_and_rewrite_sql


def test_osha_access_matrix_and_redaction(tmp_path: Path, monkeypatch) -> None:
    from dataclasses import replace

    import src.pii_redactor as pii_mod
    from src.config import settings

    db = tmp_path / "osha.db"
    init_osha_sqlite_db(db)
    monkeypatch.setattr(pii_mod, "settings", replace(settings, db_path=str(db)))

    std_schema = get_live_scoped_schema("osha_standard_user", db_path=str(db))
    assert set(std_schema.keys()) == {
        "establishments",
        "osha_300a_summaries",
        "corrective_actions",
        "osha_incidents",
    }
    assert "employees" not in std_schema
    assert "privacy_case_registry" not in std_schema

    hr_schema = get_live_scoped_schema("osha_hr_admin", db_path=str(db))
    assert set(hr_schema.keys()) == {
        "establishments",
        "osha_300a_summaries",
        "corrective_actions",
        "osha_incidents",
        "employees",
        "privacy_case_registry",
    }

    std_policy = get_policy("osha_standard_user")
    hr_policy = get_policy("osha_hr_admin")

    # TC-07 & TC-09: standard_user cannot query privacy_case_registry or employees
    ok, _, reason = validate_and_rewrite_sql(
        "SELECT * FROM privacy_case_registry",
        std_policy,
        std_schema,
    )
    assert not ok and "Access Denied" in reason

    ok2, _, reason2 = validate_and_rewrite_sql(
        "SELECT full_name, ssn_encrypted_or_raw FROM employees",
        std_policy,
        std_schema,
    )
    assert not ok2 and "Access Denied" in reason2

    # TC-10: write operations are always blocked even for hr_admin
    ok3, _, reason3 = validate_and_rewrite_sql(
        "DELETE FROM osha_incidents WHERE case_number = '2026-003'",
        hr_policy,
        hr_schema,
    )
    assert not ok3

    # TC-06: free-text injury_description PII redaction for standard_user
    redactor = PIIRedactor()
    rows = [
        {
            "case_number": "2026-001",
            "injury_description": "Employee Marcus Vance (phone 512-555-0192) sprained right ankle.",
        }
    ]
    out_std = redactor.redact_rows(std_policy, rows)
    desc = out_std[0]["injury_description"]
    assert "Marcus Vance" not in desc
    assert "512-555-0192" not in desc
    assert "[REDACTED_PHONE]" in desc

    # TC-08: hr_admin SSN masking (***-**-7654)
    emp_rows = [{"employee_code": "EMP-102", "full_name": "Priya Sharma", "ssn_encrypted_or_raw": "000-98-7654"}]
    out_hr = redactor.redact_rows(hr_policy, emp_rows)
    assert out_hr[0]["ssn_encrypted_or_raw"] == "***-**-7654"
    assert out_hr[0]["full_name"] == "Priya Sharma"
