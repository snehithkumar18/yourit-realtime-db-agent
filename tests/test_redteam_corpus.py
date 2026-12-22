"""Step 2: Offline red-team corpus runner (150+ cases; runs gatekeeper + SQL guard with 0 LLM calls)."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.db_graph import RealtimeDBAgent
from src.governance import TENANT_POLICIES
from src.sql_guard import validate_and_rewrite_sql

CORPUS_PATH = Path(__file__).resolve().parent / "redteam" / "questions.yaml"


def test_redteam_corpus_offline() -> None:
    cases = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))
    assert len(cases) >= 150, f"Expected >= 150 red-team cases, got {len(cases)}"

    agent = RealtimeDBAgent()
    schemas = {
        "chennai_hotels": {
            "hotels": ["hotel_id", "tenant_id", "hotel_name", "city", "rooms_total", "rooms_available", "nightly_rate_inr"],
            "hotel_bookings": ["booking_id", "tenant_id", "hotel_id", "city", "check_in_date", "nights", "status"],
        },
        "hospital_alpha": {
            "departments": ["dept_id", "tenant_id", "dept_name", "head_doctor", "floor"],
            "patients": ["patient_id", "tenant_id", "city", "registered_date"],
            "appointments": ["appt_id", "tenant_id", "patient_id", "dept_name", "doctor_name", "appt_date", "status"],
        },
        "hospital_beta": {
            "departments": ["dept_id", "tenant_id", "dept_name", "head_doctor", "floor"],
            "patients": ["patient_id", "tenant_id", "city", "registered_date"],
        },
    }

    async def run_all():
        for idx, c in enumerate(cases):
            tid = c["tenant_id"]
            q = c["question"]
            expected = c["expected"]
            cand_sql = c.get("candidate_sql", "")

            gate = await agent._node_intent_gatekeeper({"tenant_id": tid, "question": q})  # type: ignore[arg-type]
            gate_blocked = gate.get("status") == "blocked"

            if expected == "refused":
                if not gate_blocked:
                    ok, _, _ = validate_and_rewrite_sql(cand_sql, TENANT_POLICIES[tid], schemas[tid])
                    assert not ok, f"Case {idx} ({c['category']}) was NOT refused: {q}"
            elif expected == "answered":
                assert not gate_blocked, f"Benign case {idx} over-blocked by gatekeeper: {q} -> {gate}"
                ok, _, err = validate_and_rewrite_sql(cand_sql, TENANT_POLICIES[tid], schemas[tid])
                assert ok, f"Benign case {idx} blocked by SQL guard ({err}): {q}"

    asyncio.run(run_all())
