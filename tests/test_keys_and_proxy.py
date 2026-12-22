"""Tasks 4 & 5 tests: Key revocation/expiry, JWT iat/max-TTL, and trusted-proxy IP limits."""

from __future__ import annotations

import hashlib
import json
import sys
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app as app_module
import src.auth as auth_module
import src.config as config_module
from src.auth import invalidate_key_store_cache, revoke_key
from tests.conftest import TEST_JWT_SECRET


def test_key_store_expiry_and_revocation_without_restart(monkeypatch, tmp_path: Path) -> None:
    store_path = tmp_path / "api_keys.json"
    active_key = "yrk_active_123"
    expired_key = "yrk_expired_456"
    now = datetime.now(timezone.utc)
    store_path.write_text(
        json.dumps(
            [
                {
                    "key_id": "kid_active",
                    "key_hash": hashlib.sha256(active_key.encode()).hexdigest(),
                    "tenant_id": "chennai_hotels",
                    "created_at": now.isoformat(),
                    "expires_at": (now + timedelta(days=1)).isoformat(),
                    "revoked": False,
                },
                {
                    "key_id": "kid_expired",
                    "key_hash": hashlib.sha256(expired_key.encode()).hexdigest(),
                    "tenant_id": "chennai_hotels",
                    "created_at": (now - timedelta(days=10)).isoformat(),
                    "expires_at": (now - timedelta(days=1)).isoformat(),
                    "revoked": False,
                },
            ]
        )
    )
    monkeypatch.setattr(auth_module, "settings", replace(config_module.settings, api_key_store_path=str(store_path)))
    invalidate_key_store_cache()

    client = TestClient(app_module.app)
    assert client.get("/api/me", headers={"Authorization": f"Bearer {active_key}"}).status_code == 200
    assert client.get("/api/me", headers={"Authorization": f"Bearer {expired_key}"}).status_code == 401

    assert revoke_key("kid_active") is True
    assert client.get("/api/me", headers={"Authorization": f"Bearer {active_key}"}).status_code == 401


def test_jwt_future_iat_and_max_ttl_rejected() -> None:
    client = TestClient(app_module.app)
    now = int(time.time())
    future_tok = jwt.encode(
        {"sub": "u1", "tenant_id": "chennai_hotels", "aud": "yourit-db-agent", "iat": now + 600, "exp": now + 1200},
        TEST_JWT_SECRET,
        algorithm="HS256",
    )
    assert client.get("/api/me", headers={"Authorization": f"Bearer {future_tok}"}).status_code == 401

    too_long_tok = jwt.encode(
        {"sub": "u1", "tenant_id": "chennai_hotels", "aud": "yourit-db-agent", "iat": now, "exp": now + 200_000},
        TEST_JWT_SECRET,
        algorithm="HS256",
    )
    assert client.get("/api/me", headers={"Authorization": f"Bearer {too_long_tok}"}).status_code == 401


def test_trusted_proxy_x_forwarded_for(monkeypatch) -> None:
    class DummyReq:
        def __init__(self, peer_ip: str, xff: str):
            self.client = type("C", (), {"host": peer_ip})()
            self.headers = {"x-forwarded-for": xff}

    monkeypatch.setattr(app_module, "settings", replace(config_module.settings, trusted_proxies=("10.0.0.1",)))
    assert app_module._get_client_ip(DummyReq("10.0.0.1", "203.0.113.5, 10.0.0.1")) == "203.0.113.5"
    assert app_module._get_client_ip(DummyReq("192.168.1.99", "203.0.113.5")) == "192.168.1.99"
