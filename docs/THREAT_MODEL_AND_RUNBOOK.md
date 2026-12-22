# Threat Model, Operations Runbook & Incident Response

## 1. Trust Boundaries & Controls

| Trust Boundary | Threats | Enforced Controls | Covering Tests |
|---|---|---|---|
| **Client → API** | Unauthenticated access, tenant spoofing in body, XSS, brute-force/DoS | HS256 JWT / SHA-256 API keys (`src/auth.py`), `extra="forbid"` on `ChatRequest`, `textContent` DOM + strict CSP (`script-src 'self'`), per-principal rate limit + concurrency cap + daily token budget | `tests/test_api_auth.py` |
| **API → LLM** | PII in user question reaching Gemini/Groq, prompt injection, hallucinated answers | `PIIRedactor` (DB dictionary + phone/Aadhaar regex) before LLM, `verify_and_ground_answer` fallback | `tests/test_phase3_hardening.py`, `tests/test_canary_leaks.py` |
| **API → DB** | SQL injection, `UNION`/`1=1`/`pg_sleep`, cross-tenant/city leaks, slow-query DoS | `sqlglot` AST allowlist + deterministic `tenant_id`/`city` + `LIMIT 50`, `set_progress_handler` (SQLite), `statement_timeout` (Postgres) | `tests/test_security_and_guardrails.py`, `tests/test_phase2_enterprise.py` |
| **DB Role → Data** | Guard bypass leaking rows or PII columns | PostgreSQL `ENABLE/FORCE ROW LEVEL SECURITY`, `agent_ro` (`NOSUPERUSER NOBYPASSRLS`), column-level `SELECT` grants omitting PII | `tests/test_postgres_rls.py` (CI `postgres:16`) |

---

## 2. Operations Runbook
- **Rotate JWT Secret:** Generate a 32+ char secret, update `JWT_SECRET` in secret manager, and rolling-restart API pods (old tokens expire within `JWT_MAX_TTL`).
- **Rotate / Revoke API Key:** Generate replacement via `python -m src.auth gen-key <tenant_id>`, update `API_KEYS_JSON` (or add key ID to revocation file/store), and remove compromised hash.
- **Rotate DB Role Password:** `ALTER ROLE agent_ro WITH PASSWORD '...';`, update `DATABASE_URL`, and reload service.
- **Restore from Backup:** Restore PostgreSQL snapshot to a clean instance, re-run `python -m src.pg_setup` to verify RLS & `agent_ro` column grants, and validate `/readyz`.
- **If Canary Check Fires:** Immediately halt CI/CD promotion, treat as Severity-1 data-leak defect, inspect `safe_sql` and `query_audits`, and patch the AST/column/redaction rule before re-enabling.

## 3. Incident Response Outline
1. **Detection:** Alert on auth-failure spikes (`/metrics`), canary leak failure, `pg_roles` startup check failure, or elevated `grounding_fallback` rate.
2. **Containment:** Revoke compromised API keys / rotate `JWT_SECRET`, disable affected tenant policy if needed, and set `DEMO_MODE=false`.
3. **Investigation:** Query `db_agent_audit.db` (`query_audits` uses hashed questions, `safe_sql`, `status`, and `telemetry_events`).
4. **Notification:** Notify security lead & affected tenant administrator with exact `query_id` timeline and impact scope.
