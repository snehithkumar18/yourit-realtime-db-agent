"""Task 1 tests: Out-of-scope escalation logging, webhook delivery, failure safety, and PII exclusion."""

from __future__ import annotations

import asyncio
import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import src.db_graph as db_graph_module
from src.audit_db import DBAuditLog
from src.config import settings
from src.db_graph import RealtimeDBAgent, SQLGeneration, invalidate_query_cache


def test_out_of_scope_creates_escalation_and_notifies_webhook(monkeypatch, tmp_path: Path) -> None:
    invalidate_query_cache()
    agent = RealtimeDBAgent()
    agent.audit = DBAuditLog(str(tmp_path / "esc_audit.db"))

    async def empty_sql(*args, **kwargs):
        return SQLGeneration(sql="")

    webhook_calls = []

    def fake_webhook(esc_id, tenant_id, query_id, reason):
        webhook_calls.append((esc_id, tenant_id, query_id, reason))

    monkeypatch.setattr(agent.llm, "ainvoke_structured", empty_sql)
    monkeypatch.setattr(
        db_graph_module,
        "settings",
        replace(settings, escalation_webhook_url="http://127.0.0.1:9999/hook"),
    )
    monkeypatch.setattr(RealtimeDBAgent, "_send_escalation_webhook", staticmethod(fake_webhook))

    res = asyncio.run(agent.ask("chennai_hotels", "What is the weather for Ananya Sharma?"))
    assert "passed to the appropriate team" in res["answer"]
    escs = agent.audit.list_escalations("chennai_hotels")
    assert len(escs) == 1
    assert escs[0]["question_hash"].startswith("sha256:")
    assert "Ananya" not in str(escs[0])
    assert len(webhook_calls) == 1


def test_escalation_db_failure_does_not_claim_passed_on(monkeypatch, tmp_path: Path) -> None:
    invalidate_query_cache()
    agent = RealtimeDBAgent()
    agent.audit = DBAuditLog(str(tmp_path / "esc_fail.db"))

    async def empty_sql(*args, **kwargs):
        return SQLGeneration(sql="")

    monkeypatch.setattr(agent.llm, "ainvoke_structured", empty_sql)
    monkeypatch.setattr(agent.audit, "record_escalation", lambda **kw: False)

    res = asyncio.run(agent.ask("chennai_hotels", "Query dropped_table_xyz"))
    assert "passed to the appropriate team" not in res["answer"]
    assert "not available in your authorized scope" in res["answer"]


def test_pii_refusal_stays_plain_refusal_without_escalation(tmp_path: Path) -> None:
    invalidate_query_cache()
    agent = RealtimeDBAgent()
    agent.audit = DBAuditLog(str(tmp_path / "esc_pii.db"))

    res = asyncio.run(agent.ask("hospital_alpha", "Give me patient phone numbers"))
    assert res["status"] == "blocked"
    assert "passed to the appropriate team" not in res["answer"]
    assert agent.audit.list_escalations("hospital_alpha") == []
