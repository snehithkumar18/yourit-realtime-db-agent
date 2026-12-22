"""API authentication, tenant isolation, and error sanitization tests."""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import jwt
from fastapi.testclient import TestClient

import app as app_module
from tests.conftest import TEST_API_KEY_ALPHA, TEST_API_KEY_HOTEL, TEST_JWT_SECRET

client = TestClient(app_module.app)


def _mint(tenant_id: str, secret: str = TEST_JWT_SECRET, exp_offset: int = 3600, aud: str = "yourit-db-agent") -> str:
    now = int(time.time())
    return jwt.encode(
        {"sub": f"user-{tenant_id}", "tenant_id": tenant_id, "aud": aud, "iat": now, "exp": now + exp_offset},
        secret,
        algorithm="HS256",
    )


def test_auth_required_and_invalid_rejected() -> None:
    for method, path, body in (
        ("GET", "/api/me", None),
        ("GET", "/api/audits", None),
        ("POST", "/api/chat/stream", {"question": "hi"}),
        ("POST", "/api/tts", {"text": "hi"}),
        ("POST", "/api/demo/mutate", {"action": "update_marina_rooms"}),
    ):
        r = client.request(method, path, json=body)
        assert r.status_code == 401
        assert r.headers.get("www-authenticate") == "Bearer"

    r_bad = client.get("/api/me", headers={"Authorization": "Bearer wrong_key"})
    assert r_bad.status_code == 401


def test_valid_api_key_and_me_scope() -> None:
    r = client.get("/api/me", headers={"Authorization": f"Bearer {TEST_API_KEY_HOTEL}"})
    assert r.status_code == 200
    data = r.json()
    assert data["tenant_id"] == "chennai_hotels"
    assert data["demo_mode"] is False
    assert "blocked_tables" not in data
    assert "blocked_columns" not in data
    assert "patients" not in data["live_schema"]


def test_jwt_validation_cases() -> None:
    valid_tok = _mint("hospital_alpha")
    r = client.get("/api/me", headers={"Authorization": f"Bearer {valid_tok}"})
    assert r.status_code == 200 and r.json()["tenant_id"] == "hospital_alpha"

    expired = _mint("hospital_alpha", exp_offset=-60)
    assert client.get("/api/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401

    wrong_secret = _mint("hospital_alpha", secret="wrong-secret-key-32-bytes-long!!")
    assert client.get("/api/me", headers={"Authorization": f"Bearer {wrong_secret}"}).status_code == 401

    unknown_tenant = _mint("unknown_tenant")
    assert client.get("/api/me", headers={"Authorization": f"Bearer {unknown_tenant}"}).status_code == 401


def test_chat_forbids_body_tenant_id_and_uses_token_tenant(monkeypatch) -> None:
    # Sending tenant_id in request body must return 422
    r_422 = client.post(
        "/api/chat/stream",
        headers={"Authorization": f"Bearer {TEST_API_KEY_HOTEL}"},
        json={"tenant_id": "hospital_beta", "question": "List hotels"},
    )
    assert r_422.status_code == 422

    # Tenant passed to agent.ask comes strictly from token
    captured = {}

    class DummyAgent:
        audit = app_module._get_agent().audit

        async def ask(self, tenant_id: str, question: str, on_progress=None):
            captured["tenant_id"] = tenant_id
            captured["question"] = question
            return {
                "query_id": "q1",
                "status": "executed",
                "guardrail_reason": "",
                "generated_sql": "SELECT 1",
                "safe_sql": "SELECT 1",
                "rows": [],
                "answer": "ok",
            }

    monkeypatch.setattr(app_module, "_get_agent", lambda: DummyAgent())
    r_ok = client.post(
        "/api/chat/stream",
        headers={"Authorization": f"Bearer {TEST_API_KEY_ALPHA}"},
        json={"question": "How many departments?"},
    )
    assert r_ok.status_code == 200
    assert captured["tenant_id"] == "hospital_alpha"


def test_audits_scoped_per_tenant() -> None:
    audit = app_module._get_agent().audit
    audit.record_query("qa1", "chennai_hotels", "Hotel q", "", "", "executed", "", 1, 10.0)
    audit.record_query("qa2", "hospital_alpha", "Alpha q", "", "", "executed", "", 1, 10.0)

    r_hotel = client.get("/api/audits", headers={"Authorization": f"Bearer {TEST_API_KEY_HOTEL}"})
    assert r_hotel.status_code == 200
    tids = {a["tenant_id"] for a in r_hotel.json()["audits"]}
    assert tids == {"chennai_hotels"}


def test_mutate_returns_404_when_demo_mode_off() -> None:
    r = client.post(
        "/api/demo/mutate",
        headers={"Authorization": f"Bearer {TEST_API_KEY_HOTEL}"},
        json={"action": "update_marina_rooms"},
    )
    assert r.status_code == 404


def test_worker_errors_are_sanitized(monkeypatch) -> None:
    class FailingAgent:
        audit = app_module._get_agent().audit

        async def ask(self, tenant_id: str, question: str, on_progress=None):
            raise RuntimeError("SECRET_DB_PATH C:/secret/enterprise.db failed")

    monkeypatch.setattr(app_module, "_get_agent", lambda: FailingAgent())
    r = client.post(
        "/api/chat/stream",
        headers={"Authorization": f"Bearer {TEST_API_KEY_HOTEL}"},
        json={"question": "Trigger error"},
    )
    assert r.status_code == 200
    body = r.text
    assert "Internal error. Reference:" in body
    assert "SECRET_DB_PATH" not in body
