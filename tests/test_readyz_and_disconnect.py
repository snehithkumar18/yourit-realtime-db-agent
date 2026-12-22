"""Task 9 tests: /readyz fails when DB is down, and client disconnect cancels LLM worker."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app as app_module
from tests.conftest import TEST_API_KEY_HOTEL


def test_readyz_returns_503_when_db_down(monkeypatch) -> None:
    agent = app_module._get_agent()

    async def broken_introspect(_tid: str):
        raise RuntimeError("Database connection lost")

    monkeypatch.setattr(agent.db, "introspect", broken_introspect)
    client = TestClient(app_module.app)
    r = client.get("/readyz")
    assert r.status_code == 503
    assert r.json() == {"status": "not_ready"}


def test_client_disconnect_cancels_worker_and_stops_llm(monkeypatch) -> None:
    llm_calls = {"count": 0}
    cancelled = {"flag": False}

    class SlowAgent:
        audit = app_module._get_agent().audit

        async def ask(self, tenant_id: str, question: str, on_progress=None):
            llm_calls["count"] += 1
            try:
                await asyncio.sleep(5.0)
                llm_calls["count"] += 1  # Should never reach second LLM call
            except asyncio.CancelledError:
                cancelled["flag"] = True
                raise
            return {"query_id": "q", "status": "executed", "guardrail_reason": "", "generated_sql": "", "safe_sql": "", "rows": [], "answer": "done"}

    monkeypatch.setattr(app_module, "_get_agent", lambda: SlowAgent())

    class FakeRequest:
        client = type("C", (), {"host": "127.0.0.1"})()
        headers = {}
        calls = 0

        async def is_disconnected(self) -> bool:
            self.calls += 1
            return self.calls >= 2

    async def _run():
        resp = await app_module.chat_stream(
            app_module.ChatRequest(question="Slow query"),
            FakeRequest(),  # type: ignore[arg-type]
            app_module.Principal(subject="test-sub", tenant_id="chennai_hotels"),
        )
        async for _ in resp.body_iterator:
            pass
        await asyncio.sleep(0.05)

    asyncio.run(_run())
    assert cancelled["flag"] is True
    assert llm_calls["count"] == 1
