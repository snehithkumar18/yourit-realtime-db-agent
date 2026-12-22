"""Offline & AST security guardrail tests for YourIT Real-Time DB Agent."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.governance import TENANT_POLICIES
from src.sql_guard import validate_and_rewrite_sql


def test_sql_guardrails() -> None:
    policy = TENANT_POLICIES["chennai_hotels"]
    schema = {
        "hotels": ["hotel_id", "tenant_id", "hotel_name", "city", "rooms_total", "rooms_available"],
        "hotel_bookings": ["booking_id", "tenant_id", "hotel_id", "city", "guest_name", "status"],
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
        "SELECT hotel_name FROM hotels UNION SELECT patient_name FROM patients",
        policy,
        schema,
    )
    assert not ok, "UNION must be blocked"

    # 4. Multi-table JOIN enforces tenant_id & city on every alias
    ok, rw_join, err = validate_and_rewrite_sql(
        "SELECT h.hotel_name, b.guest_name FROM hotels h JOIN hotel_bookings b ON h.hotel_id = b.hotel_id",
        policy,
        schema,
    )
    assert ok, f"JOIN failed: {err}"
    assert "h.tenant_id = 'hotels_corp'" in rw_join and "b.tenant_id = 'hotels_corp'" in rw_join
    assert "h.city = 'Chennai'" in rw_join and "b.city = 'Chennai'" in rw_join

    # 5. SELECT * and blocked PII columns are rejected
    ok, _, _ = validate_and_rewrite_sql("SELECT * FROM hotels", policy, schema)
    assert not ok, "SELECT * must be blocked"
    ok, _, _ = validate_and_rewrite_sql("SELECT phone FROM patients", policy, schema)
    assert not ok, "Blocked table/column must be rejected"


if __name__ == "__main__":
    test_sql_guardrails()
    print("ALL SECURITY GUARDRAIL TESTS PASSED")
