"""Tests for all 5 security & validation fixes (uptime redactor, PG redactor fail-closed, DB_CONSOLE_ENABLED, write validation, UI confirm)."""

from __future__ import annotations

import asyncio
import sys
import time
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app as app_module
import src.config as config_module
import src.pii_redactor as redactor_module
from src.config import Settings, validate_runtime_config
from src.pii_redactor import PIIRedactor
from tests.conftest import (
    TEST_API_KEY_ALPHA_ADMIN,
    TEST_API_KEY_HOTEL,
    TEST_API_KEY_HOTEL_ADMIN,
)


def test_pii_redactor_loads_on_first_call_even_with_low_uptime(monkeypatch) -> None:
    # Simulate machine uptime of only 10 seconds (< 600s TTL)
    monkeypatch.setattr(time, "monotonic", lambda: 10.0)
    redactor = PIIRedactor(refresh_ttl_s=600.0)
    redacted, count = redactor.redact("hospital_alpha", "Check Ananya Sharma")
    assert "Ananya" not in redacted and count >= 1


def test_pii_redactor_postgres_failure_blocks_llm(monkeypatch) -> None:
    monkeypatch.setattr(
        redactor_module,
        "settings",
        replace(config_module.settings, db_backend="postgres", database_url="postgresql://u:p@h/db", pg_redactor_url=""),
    )
    redactor = PIIRedactor(refresh_ttl_s=600.0)
    with pytest.raises(RuntimeError, match="Failed to load PII redaction terms"):
        asyncio.run(redactor.aredact("hospital_alpha", "Check Ananya"))


def test_db_console_disabled_returns_404_and_refused_in_production(monkeypatch) -> None:
    with pytest.raises(RuntimeError, match="DB_CONSOLE_ENABLED"):
        validate_runtime_config(
            Settings(
                app_env="production",
                demo_mode=False,
                db_console_enabled=True,
                database_url="postgresql://u:p@h/db",
                jwt_secret="x" * 32,
            )
        )

    client = TestClient(app_module.app)
    monkeypatch.setattr(app_module, "settings", replace(config_module.settings, db_console_enabled=False))
    assert client.get("/db-console").status_code == 404
    assert (
        client.get("/api/db/records?table=hotels", headers={"Authorization": f"Bearer {TEST_API_KEY_HOTEL_ADMIN}"}).status_code
        == 404
    )
    # Query key gets 403 when console is enabled
    monkeypatch.setattr(app_module, "settings", replace(config_module.settings, db_console_enabled=True))
    assert (
        client.get("/api/db/records?table=hotels", headers={"Authorization": f"Bearer {TEST_API_KEY_HOTEL}"}).status_code
        == 403
    )


def test_write_validation_returns_400_on_bad_types_missing_fields_and_foreign_ids() -> None:
    client = TestClient(app_module.app)
    h_hotel = {"Authorization": f"Bearer {TEST_API_KEY_HOTEL_ADMIN}"}
    h_alpha = {"Authorization": f"Bearer {TEST_API_KEY_ALPHA_ADMIN}"}

    # Missing required fields -> 400
    r_miss = client.post("/api/db/records", headers=h_hotel, json={"table": "hotels", "data": {"hotel_name": "X"}})
    assert r_miss.status_code == 400

    # Bad integer type -> 400 (never 500)
    r_type = client.post(
        "/api/db/records",
        headers=h_hotel,
        json={"table": "hotels", "data": {"hotel_name": "X", "rooms_total": "abc", "rooms_available": 5, "nightly_rate_inr": 5000}},
    )
    assert r_type.status_code == 400

    # Nonexistent / cross-tenant patient_id -> 400
    r_fk = client.post(
        "/api/db/records",
        headers=h_alpha,
        json={"table": "appointments", "data": {"patient_id": 99999, "dept_name": "Cardiology", "doctor_name": "Dr. X", "appt_date": "2026-12-22", "status": "SCHEDULED"}},
    )
    assert r_fk.status_code == 400


def test_db_console_ui_has_confirm_dialogs_for_update_and_delete() -> None:
    js = (Path(__file__).resolve().parent.parent / "static" / "db_console.js").read_text(encoding="utf-8")
    assert "window.confirm(`Confirm updating row" in js
    assert "window.confirm(`Confirm deleting row" in js
