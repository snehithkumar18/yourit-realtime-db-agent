# Incident Response Plan — YourIT Real-Time DB Agent

## 1. Severity Classification
- **SEV-1 (Critical):** Canary PII/PHI leak detected, cross-tenant data exposure, or `agent_ro` role found with `rolsuper`/`rolbypassrls`.
- **SEV-2 (High):** Auth bypass / brute-force spike, SQL guard bypass, or `DEMO_MODE=true` in production.
- **SEV-3 (Medium):** Elevated `grounding_fallback` rate, LLM provider outage, or budget exhaustion (`429`).

## 2. Response Workflow
1. **Detect:** Monitor `/metrics` (`blocked_total`, `rate_limit_rejections`, `budget_rejections`, `worker_errors`), `/readyz`, and nightly canary alerts.
2. **Contain:**
   - Revoke compromised API keys immediately (`python -m src.auth revoke-key <key_id>` — effective within 15s).
   - Rotate `JWT_SECRET` and restart API instances.
   - Ensure `DEMO_MODE=false` and `APP_ENV=production`.
3. **Investigate:** Query `db_agent_audit.db` (`query_audits`, `telemetry_events`, `escalations`) using `query_id` and `sha256:` question hashes (no raw PII stored).
4. **Recover & Notify:** Patch AST/policy rules (`config/policies.json`), re-run `pytest` + canary suite, and notify affected tenant admins with exact timeline.
