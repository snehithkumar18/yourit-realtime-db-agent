"""Phase 3 tests: PII redaction, grounding verifier, token-aware gatekeeper, headers, and observability."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app as app_module
from src.pii_redactor import PIIRedactor, verify_and_ground_answer


def test_question_pii_redactor_catches_names_phones_and_aadhaar() -> None:
    redactor = PIIRedactor(refresh_ttl_s=600.0)
    text = "Check Ananya Sharma phone +91-9876500011 and AADHAAR-1111-2222"
    redacted, count = redactor.redact("hospital_alpha", text)
    assert "Ananya" not in redacted
    assert "9876500011" not in redacted
    assert "1111-2222" not in redacted
    assert "[REDACTED]" in redacted
    assert count >= 3


def test_grounding_verifier_discards_hallucinated_numbers_and_names() -> None:
    rows = [{"hotel_name": "Marina Bay Grand", "rooms_available": 18}]
    q = "How many rooms at Marina Bay Grand?"

    ok_ans, fb1 = verify_and_ground_answer("Marina Bay Grand has 18 rooms available.", rows, q)
    assert not fb1 and "18" in ok_ans

    bad_ans, fb2 = verify_and_ground_answer("Marina Bay Grand has 99 rooms and Taj Palace has 50.", rows, q)
    assert fb2 is True
    assert "99" not in bad_ans and "Taj" not in bad_ans
    assert "Marina Bay Grand" in bad_ans and "18" in bad_ans


def test_token_aware_gatekeeper_avoids_false_positives() -> None:
    agent = app_module._get_agent()
    res1 = asyncio.run(
        agent._node_intent_gatekeeper({"tenant_id": "chennai_hotels", "question": "Do you have headphone rentals?"})  # type: ignore[arg-type]
    )
    assert res1["status"] == "checking"
    res2 = asyncio.run(
        agent._node_intent_gatekeeper({"tenant_id": "chennai_hotels", "question": "What is the last update on rooms?"})  # type: ignore[arg-type]
    )
    assert res2["status"] == "checking"


def test_security_headers_healthz_and_metrics() -> None:
    client = TestClient(app_module.app)
    r_home = client.get("/")
    assert r_home.status_code == 200
    assert "script-src 'self'" in r_home.headers.get("content-security-policy", "")
    assert r_home.headers.get("x-content-type-options") == "nosniff"
    assert r_home.headers.get("referrer-policy") == "no-referrer"

    assert client.get("/healthz").status_code == 200
    assert client.get("/metrics").status_code == 200
    assert client.get("/api/tts").status_code in (404, 405)
