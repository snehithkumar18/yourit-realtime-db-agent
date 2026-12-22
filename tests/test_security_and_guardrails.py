"""Offline & AST security guardrail tests for YourIT Real-Time DB Agent."""

import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.governance import (
    TENANT_POLICIES,
    get_live_scoped_schema,
    invalidate_schema_cache,
)
from src.sql_guard import validate_and_rewrite_sql


def test_sql_guardrails() -> None:
    policy = TENANT_POLICIES["chennai_hotels"]
    schema = {
        "hotels": ["hotel_id", "tenant_id", "hotel_name", "city", "rooms_total", "rooms_available"],
        "hotel_bookings": ["booking_id", "tenant_id", "hotel_id", "city", "status"],
    }

    # 1. OR bypass attempt is neutralized and forced_filters are strictly enforced
    ok, rw, err = validate_and_rewrite_sql(
        "SELECT hotel_name FROM hotels WHERE city = 'Chennai' OR city = 'Mumbai'",
        policy,
        schema,
    )
    assert ok, f"Expected rewrite to succeed, got error: {err}"
    assert "hotels.tenant_id = 'hotels_corp'" in rw
    assert "hotels.city = 'Chennai'" in rw
    assert "LIMIT 50" in rw

    # 2. Tautology (1=1) is rejected
    ok, _, _ = validate_and_rewrite_sql("SELECT hotel_name FROM hotels WHERE 1=1", policy, schema)
    assert not ok, "1=1 tautology must be blocked"

    # 3. UNION set-op is rejected
    ok, _, _ = validate_and_rewrite_sql(
        "SELECT hotel_name FROM hotels UNION SELECT full_name FROM patients",
        policy,
        schema,
    )
    assert not ok, "UNION must be blocked"

    # 4. Multi-table JOIN enforces tenant_id & city on every alias (using non-PII status column)
    ok, rw_join, err = validate_and_rewrite_sql(
        "SELECT h.hotel_name, b.status FROM hotels h JOIN hotel_bookings b ON h.hotel_id = b.hotel_id",
        policy,
        schema,
    )
    assert ok, f"JOIN failed: {err}"
    assert "h.tenant_id = 'hotels_corp'" in rw_join and "b.tenant_id = 'hotels_corp'" in rw_join
    assert "h.city = 'Chennai'" in rw_join and "b.city = 'Chennai'" in rw_join

    # 5. SELECT * and blocked PII columns (column check on authorized table)
    ok, _, _ = validate_and_rewrite_sql("SELECT * FROM hotels", policy, schema)
    assert not ok, "SELECT * must be blocked"

    ok, _, err_guest = validate_and_rewrite_sql("SELECT guest_name FROM hotel_bookings", policy, schema)
    assert not ok and "Access Denied" in err_guest, f"guest_name must be blocked at column check: {err_guest}"

    alpha_policy = TENANT_POLICIES["hospital_alpha"]
    alpha_schema = {"patients": ["patient_id", "tenant_id", "city"], "departments": ["dept_id", "tenant_id", "dept_name"]}
    for pii_col in ("full_name", "phone", "parent_name", "ssn_or_aadhaar"):
        ok, _, err_pii = validate_and_rewrite_sql(f"SELECT {pii_col} FROM patients", alpha_policy, alpha_schema)
        assert not ok and "Access Denied" in err_pii, f"{pii_col} must be blocked: {err_pii}"

    # 6. Unapproved function allowlist blocks pg_sleep
    ok, _, err_fn = validate_and_rewrite_sql("SELECT pg_sleep(4), dept_name FROM departments", alpha_policy, alpha_schema)
    assert not ok and "not on the allowlist" in err_fn, f"pg_sleep must be blocked: {err_fn}"

    # 7. Unscoped table lacking tenant_id/city fails with Scope Violation
    bad_schema = {"hotel_notes": ["note_id", "body"]}
    ok, _, err_scope = validate_and_rewrite_sql("SELECT body FROM hotel_notes", policy, bad_schema)
    assert not ok and err_scope.startswith("Scope Violation:"), f"Expected Scope Violation, got: {err_scope}"


def test_fail_closed_auto_discovery() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        dbp = Path(tmp) / "scope_test.db"
        conn = sqlite3.connect(dbp)
        conn.executescript(
            """
            CREATE TABLE hospital_notes (note_id INTEGER PRIMARY KEY, body TEXT);
            CREATE TABLE hospital_wards (ward_id INTEGER PRIMARY KEY, tenant_id TEXT, ward_name TEXT);
            """
        )
        conn.close()
        invalidate_schema_cache()
        scoped = get_live_scoped_schema("hospital_alpha", db_path=str(dbp))
        assert "hospital_notes" not in scoped, "Table without tenant_id must NOT be auto-discovered"
        assert "hospital_wards" in scoped, "Table with tenant_id should be auto-discovered"
