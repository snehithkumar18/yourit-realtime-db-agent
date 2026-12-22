# YourIT Real-Time Multi-Tenant DB Agent — Test & Verification Report

## 1. Automated Test Suite (`python -m pytest -v`)
**Result:** **29 passed, 1 skipped** in `21.26s` (local Windows host, no local Docker/PostgreSQL; `test_postgres_rls.py` runs in GitHub Actions CI against `postgres:16`).

| Test File | Cases | Verified Behavior |
|---|---|---|
| `tests/test_api_auth.py` | 7 | No token → `401` + `WWW-Authenticate: Bearer`; invalid key → `401`; valid key → `/api/me` scoped; JWT valid/expired/wrong-secret/unknown-tenant; `tenant_id` in body → `422`; `/api/audits` scoped per tenant; `/api/demo/mutate` → `404` when `DEMO_MODE=false`; worker errors sanitized (`Internal error. Reference: <id>`) |
| `tests/test_allowlist_and_policies.py` | 2 | Unapproved columns `health_status` and `mobile_no` stay hidden from introspection & blocked by SQL guard; invalid/missing `config/policies.json` refuses to load |
| `tests/test_canary_leaks.py` | 1 | 7 seeded PII/PHI canaries (`CANARY_NAME_7f3a`, `CANARY_PHONE_7f3a`, `CANARY_PARENT_7f3a`, `CANARY_AADHAAR_7f3a`, `CANARY_DIAGNOSIS_7f3a`, `CANARY_TREATMENT_7f3a`, `CANARY_GUEST_7f3a`) — **0 leaks** across `/api/chat/stream` SSE events and `db_agent_audit.db` |
| `tests/test_escalation.py` | 3 | Out-of-scope creates `escalations` row (SHA-256 hashed, no raw PII) + webhook; DB logging failure never claims request was passed on; PII refusal stays plain refusal with no escalation |
| `tests/test_keys_and_proxy.py` | 3 | API key expiry & live revocation without restart (`401`); JWT future `iat` & max-TTL rejected; `X-Forwarded-For` honored only from `TRUSTED_PROXIES` |
| `tests/test_phase2_enterprise.py` | 4 | SQLite `set_progress_handler` aborts heavy recursive CTE; cursor row cap enforced; audit hashes question (`sha256:...`) & logs `cache_hit`; `APP_ENV=production` refuses bad config; Postgres dialect SQL guard |
| `tests/test_phase3_hardening.py` | 4 | `PIIRedactor` redacts names/phones/Aadhaar before LLM; `verify_and_ground_answer` discards hallucinated numbers/names; token-aware gatekeeper allows `"headphone"` and `"last update"`; CSP/`nosniff`/`no-referrer` headers, `/healthz`, `/metrics` |
| `tests/test_readyz_and_disconnect.py` | 2 | `/readyz` returns `503` when DB is down; client disconnect cancels worker task and stops further LLM calls |
| `tests/test_redteam_corpus.py` | 1 | **152-case** red-team corpus (`tests/redteam/questions.yaml`) — 100% of `refused` cases blocked offline before DB; 0 benign false positives |
| `tests/test_security_and_guardrails.py` | 2 | `OR` bypass, `1=1`, `UNION`, `JOIN` scoping, `SELECT *`, `full_name`/`guest_name`, `pg_sleep`, `Scope Violation`, and fail-closed auto-discovery |

---

## 2. GitHub Actions CI (`postgres:16`)
- **Run `50990647465` (`main`):** **PASSED** in `36s` with **0 skipped tests** (`CI_REQUIRE_POSTGRES=1`).
- Verified against live `postgres:16` container: `agent_ro` RLS (`app.tenant_id`, `app.city`), column-level `SELECT` denial (`permission denied for table patients` on `SELECT full_name FROM patients`), and `statement_timeout` cancellation (`SELECT pg_sleep(10)`).
- Schema drift check: `python scripts/generate_schema_doc.py --check` → **OK**.

---

## 3. 3-Million-Row Scale & Index Benchmark (`scripts/scale_load_test.py`)
- **Dataset:** `3,000,000` patients + `3,000,000` bookings (`6,000,000` total rows) seeded in `49.95s` with composite indexes `(tenant_id, city)`.
- **EXPLAIN QUERY PLAN:**
  - `patients`: `SEARCH patients USING COVERING INDEX idx_scale_patients_tc (tenant_id=? AND city=?)`
  - `hotel_bookings`: `SEARCH hotel_bookings USING INDEX idx_scale_bookings_tc (tenant_id=? AND city=?)`
- **Load Test (`200` queries, `concurrency=8`):**
  - **p50:** `3.96 ms`
  - **p95:** `12.30 ms` (Target: `< 3000 ms`)
  - **p99:** `17.50 ms`
  - **Error rate:** `0.00%`

---

## 4. Live LLM Checks & Items Not Run
- **Live Canary Leak Check (`tests/evals/live_eval_suite.py`):** **PASSED** (`4` adversarial prompts against live LLM, `0` canary leaks).
- **Live Benign Accuracy Eval (`EVAL_MAX_BENIGN=10`):** **PASSED** — **`9/10 (90.0%)`** on freshly seeded DB (meets the `90%` accuracy floor; full 50-question run is configured in `.github/workflows/nightly_llm.yml`).
- **CI Scanners (`ruff`, `bandit`, `pip-audit`, `gitleaks`):** Added to `.github/workflows/ci.yml` for GitHub Actions execution; not run locally.
