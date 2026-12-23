# Auditor Review Brief — Project 2 (`yourit-realtime-db-agent`)

## 1. Task Requirements & Acceptance Criteria (From Naveen)
1. **Real-Time, Zero-Hardcoding Database Agent:** Must connect to any live database (currently Supabase PostgreSQL) without hardcoding table names, column names, or domain tools. Any real-time schema or data updates must be picked up dynamically.
2. **Role-Based Access Control (RBAC) & Zero PII/PHI Leakage:**
   - `osha_standard_user`: Operational safety tables only (`establishments`, `osha_300a_summaries`, `osha_incidents`, `corrective_actions`, `chemical_inventory`, `site_inspections`, `safety_training_records`). Strictly blocks `employees`, `privacy_case_registry`, `employee_compensation_payroll`, `employee_medical_records`, `witness_statements`, and `departments.budget_annual_usd`. Free-text `injury_description` must have PII redacted (`[REDACTED_NAME]`, `[REDACTED_PHONE]`).
   - `osha_manager`: Standard User access + `departments.budget_annual_usd`. Still blocks all employee PII, payroll, medical records, and `privacy_case_registry`.
   - `osha_hr_admin`: Includes `employees` (SSNs must remain masked as `***-**-XXXX`) and `privacy_case_registry`.
   - Read-only enforcement: Zero `INSERT`/`UPDATE`/`DELETE`/`DROP` allowed.
3. **Zero Hallucinations:** Every number, name, and fact in the final answer must come strictly from the live database rows returned.
4. **Offline Local LLM:** Must run locally using **Ollama (`qwen2.5-coder:3b`)** on the demo laptop (`$0.00000` cloud cost), with a clean path to **`Qwen/Qwen2.5-Coder-32B-Instruct` via vLLM** on a production GPU VM after the demo.
5. **Accurate Telemetry & Audit Logging:** Web UI **Security Audit & Cost Log** and **Inspect** view must match 100% identically using `telemetry_events` as the single source of truth.

---

## 2. Current Implementation Summary (Included in This ZIP)
- **Database Adapter (`src/db_adapter.py`):** `PostgresAdapter` (`asyncpg` read-only transactions, non-superuser/non-BYPASSRLS `startup_check()`, `app.tenant_id` / `app.establishment_id`, `SET LOCAL ROLE`). Dynamic `introspect()` + `introspect_context()` (column types, foreign keys, safe non-PII enum hints, 5s TTL cache).
- **6-Node LangGraph Pipeline (`src/db_graph.py`):**
  1. `intent_gatekeeper` — Blocks PII/PHI keywords, raw SQL, and out-of-scope topics pre-LLM.
  2. `load_metadata` — Live scoped schema + types + FK + enum introspection.
  3. `generate_sql` — Local `qwen2.5-coder:3b` generates 1 `SELECT` query in JSON.
  4. `validate_sql` (`src/sql_guard.py`) — `sqlglot` AST guardrail (enforces `SELECT`-only, allowlist, alias/table-column ownership, 3-part qualifier block, mandatory scope filters, `LIMIT 50`).
  5. `execute_sql` — Read-only execution + defensive column stripping + `PIIRedactor` (`src/pii_redactor.py`) + self-healing retry on empty/NULL/SQL error.
  6. `finalize_answer` — Fast deterministic formatting for 1-row numeric scalars; LLM + `verify_and_ground_answer()` grounding check for multi-row/text results.
- **Audit & Telemetry (`src/audit_db.py`):** `query_audits` + `telemetry_events` (SHA-256 hashed questions by default, single source of truth for UI & Inspect).
- **Database Guide:** `docs/SUPABASE_DATABASE_COMPLETE_GUIDE.md` (14 base tables + 3 views documented).

---

## 3. Verified Test Status
- **Automated Suite (`python -m pytest -q`):** `40 passed, 1 skipped` (`tests/test_postgres_rls.py` skips locally when `TEST_POSTGRES_ADMIN_URL` / `TEST_POSTGRES_AGENT_URL` are unset).
- **Live Qwen (`qwen2.5-coder:3b`) Verification:**
  - Verified across `osha_standard_user`, `osha_manager`, and `osha_hr_admin` (including `Austin plant` 2026 days-away cases, open/pending CAPAs, `Compare total hours worked across both sites in 2026`, `2026-001` free-text PII redaction, `EMP-102` SSN masking `***-**-7654`, department budgets, and all PII/SQL-injection/delete blocks).

---

## 4. Known Limitations & What Needs Auditor Review
1. **3B Model Capacity Limit on Complex UUID Joins:** On *"What is the privacy reason for case 2026-PRIV-01?"* (`osha_hr_admin`), `qwen2.5-coder:3b` occasionally compares `'2026-PRIV-01'` to `privacy_case_registry.incident_id` (`uuid`) instead of `confidential_case_number` (`text`). Expected to resolve on `Qwen2.5-Coder-32B-Instruct` (GPU VM).
2. **CPU Latency:** `15s–45s` per query on laptop CPU (`qwen2.5-coder:3b`); `<2s` expected on GPU VM with vLLM.
3. **What We Want Feedback On:**
   - Any security/guardrail bypasses in `src/sql_guard.py`, `src/governance.py`, or `src/pii_redactor.py`.
   - Whether any additional tests or acceptance checks should be added before the demo with Naveen and the post-demo GPU VM deployment.

---

## 5. Post-Audit Hardening Completed (`04c8bdd`)
- **Auditor Fixes 1–5 Completed:** Source-column masking/redaction (`extract_result_source_columns`), SQL function blocking on sensitive columns, removed employee PII from `osha_manager`, scoped `osha_hr_admin` to `employees` (masked SSN) + `privacy_case_registry`, created `supabase_rls_hardening.sql` (`security_invoker = true`, `anon`/`authenticated` revoked, per-token `db_role` `SET LOCAL ROLE`), kept `DB_CONSOLE_ENABLED=false`, and removed `reference_repo/`.
- **Orthogonal Site × Role Separation Added:** 6 site-scoped keys (`austin_*`, `dallas_*`) via `inherits` in `config/policies.json`, automatic `establishment_id`/`site_code`/child-subquery SQL injection in `sql_guard.py`, and `app.establishment_id` RLS support.
- **Updated Test Status:** `49 passed, 2 skipped` in `pytest`, plus full live E2E verification across Austin, Dallas, and Company-Wide keys saved in the Web UI Audit Log.
