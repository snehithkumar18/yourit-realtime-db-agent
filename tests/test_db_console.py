"""Tests for /db-console and tenant-scoped /api/db/records CRUD + audit logging."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app as app_module
from tests.conftest import (
    TEST_API_KEY_ALPHA,
    TEST_API_KEY_ALPHA_ADMIN,
    TEST_API_KEY_HOTEL,
    TEST_API_KEY_HOTEL_ADMIN,
)

client = TestClient(app_module.app)


def test_db_console_route_and_auth() -> None:
    r = client.get("/db-console")
    assert r.status_code == 200
    assert "onclick=" not in r.text
    assert "script-src 'self'" in r.headers.get("content-security-policy", "")

    assert client.get("/api/db/records?table=hotels").status_code == 401
    # Query-only key gets 403 on /api/db/*
    assert client.get("/api/db/records?table=hotels", headers={"Authorization": f"Bearer {TEST_API_KEY_HOTEL}"}).status_code == 403


def test_db_records_crud_enforces_tenant_policy_and_audits() -> None:
    h_hotel = {"Authorization": f"Bearer {TEST_API_KEY_HOTEL_ADMIN}"}
    h_alpha = {"Authorization": f"Bearer {TEST_API_KEY_ALPHA_ADMIN}"}

    # 1. Insert approved hotel row (server forces tenant_id & city)
    r_ins = client.post(
        "/api/db/records",
        headers=h_hotel,
        json={
            "table": "hotels",
            "data": {"hotel_name": "Test Marina Villa", "rooms_total": 30, "rooms_available": 10, "nightly_rate_inr": 5500},
        },
    )
    assert r_ins.status_code == 200, r_ins.text
    row_id = r_ins.json()["row_id"]

    # 2. Update that row
    r_upd = client.patch(
        "/api/db/records",
        headers=h_hotel,
        json={"table": "hotels", "row_id": row_id, "data": {"rooms_available": 24}},
    )
    assert r_upd.status_code == 200, r_upd.text

    # 3. Blocked table & blocked column attempts return 403 and log db_write_blocked
    assert client.post(
        "/api/db/records", headers=h_hotel, json={"table": "patients", "data": {"city": "Chennai"}}
    ).status_code == 403
    assert client.post(
        "/api/db/records", headers=h_hotel, json={"table": "hotel_bookings", "data": {"guest_name": "Evil"}}
    ).status_code == 403

    # 4. Cross-tenant delete attempt from hospital_alpha on hotels -> 403
    assert client.delete(f"/api/db/records?table=hotels&row_id={row_id}", headers=h_alpha).status_code == 403

    # 5. Delete own row
    r_del = client.delete(f"/api/db/records?table=hotels&row_id={row_id}", headers=h_hotel)
    assert r_del.status_code == 200

    # 6. Audit log contains db_write and db_write_blocked entries
    audits = client.get("/api/audits", headers=h_hotel).json()["audits"]
    statuses = {a["status"] for a in audits}
    assert "db_write" in statuses and "db_write_blocked" in statuses


def test_nl_write_preview_blocks_pii_and_does_not_mutate_until_confirmed(monkeypatch) -> None:
    h_hotel = {"Authorization": f"Bearer {TEST_API_KEY_HOTEL_ADMIN}"}
    agent = app_module._get_agent()

    async def fake_plan(system, user, schema, stage="nl_write_plan"):
        if "guest" in user.lower() or "patients" in user.lower():
            return app_module.WritePlan(action="update", table="hotel_bookings", row_id=1, data={"guest_name": "Leak"})
        return app_module.WritePlan(
            action="update",
            table="hotels",
            match_column="hotel_name",
            match_value="Marina Bay Grand",
            data={"rooms_available": 33},
        )

    monkeypatch.setattr(agent.llm, "ainvoke_structured", fake_plan)

    # 1. PII column write plan is blocked (403)
    r_blk = client.post("/api/db/nl-preview", headers=h_hotel, json={"instruction": "Change guest name to Leak"})
    assert r_blk.status_code == 403

    # 2. Valid English update returns preview WITHOUT modifying DB yet
    r_prev = client.post(
        "/api/db/nl-preview",
        headers=h_hotel,
        json={"instruction": "Set Marina Bay Grand rooms_available to 33"},
    )
    assert r_prev.status_code == 200, r_prev.text
    prev = r_prev.json()
    assert prev["action"] == "update"
    assert prev["table"] == "hotels"
    assert prev["data"] == {"rooms_available": 33}
    assert prev["before_row"]["rooms_available"] != 33


def test_nl_write_preview_normalizes_schema_formats_and_warns_on_missing_cols(monkeypatch) -> None:
    h_alpha = {"Authorization": f"Bearer {TEST_API_KEY_ALPHA_ADMIN}"}
    agent = app_module._get_agent()

    async def fake_insert_plan(system, user, schema, stage="nl_write_plan"):
        if "incomplete" in user.lower():
            return app_module.WritePlan(
                action="insert",
                table="departments",
                data={"dept_name": "urology", "head_doctor": "naveen"},
            )
        return app_module.WritePlan(
            action="insert",
            table="departments",
            data={"dept_name": "urology", "head_doctor": "naveen", "floor": "5th floor"},
        )

    monkeypatch.setattr(agent.llm, "ainvoke_structured", fake_insert_plan)

    r_full = client.post(
        "/api/db/nl-preview",
        headers=h_alpha,
        json={"instruction": "Add urology department led by naveen on 5th floor"},
    )
    assert r_full.status_code == 200, r_full.text
    d = r_full.json()
    assert d["data"] == {"dept_name": "Urology", "head_doctor": "Dr. Naveen", "floor": 5}
    assert d["missing_columns"] == []
    assert d["warning"] == ""

    r_inc = client.post(
        "/api/db/nl-preview",
        headers=h_alpha,
        json={"instruction": "Add incomplete urology led by naveen"},
    )
    assert r_inc.status_code == 200, r_inc.text
    d2 = r_inc.json()
    assert "floor" in d2["missing_columns"]
    assert "Incomplete information" in d2["warning"]
