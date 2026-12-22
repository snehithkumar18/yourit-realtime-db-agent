# YourIT Real-Time Multi-Tenant Database Agent

Enterprise, zero-trust, multi-tenant **Real-Time Database Chat Agent** built with **LangGraph**, **FastAPI + SSE**, **sqlglot AST Guardrails**, **Bearer Auth (JWT / SHA-256 API Keys)**, **SQLite (`?mode=ro`) / PostgreSQL (`asyncpg`)**, and **Gemini 2.5 Flash / Groq** failover.

> **Voice Status:** Voice input (`SpeechRecognition`) and neural TTS (`edge-tts` `/api/tts`) are implemented in `static/index.html` and `app.py`, and are currently paused in the UI via `VOICE_ENABLED = false`.

## Key Features
- **Bearer Auth & Server-Derived Tenant (`src/auth.py`):** Every `/api/*` endpoint requires a verified HS256 JWT (`exp`, `sub`, `aud`, `tenant_id`) or SHA-256 API key (`API_KEYS_JSON`). `ChatRequest` forbids client-supplied `tenant_id`.
- **Fail-Closed Zero-Trust AST SQL Guardrail (`src/sql_guard.py`):** Enforces `SELECT`-only queries, blocks `SELECT *`, `UNION`/`INTERSECT`/`EXCEPT`, `1=1` tautologies, unapproved functions (`pg_sleep`), and PII/PHI columns (`full_name`, `guest_name`, `phone`, `ssn_or_aadhaar`, `diagnosis`, `treatment_plan`), and injects `tenant_id` + `forced_filters` across all tables and `JOIN`s with `LIMIT 50`.
- **Fail-Closed Live Schema Discovery (`src/governance.py`):** Only exposes tables containing every required `forced_filters` column (`tenant_id`, plus `city` for city-scoped tenants).
- **Strict DB-Only Grounding (`src/db_graph.py`):** Zero-hallucination answer synthesis; blocked columns are stripped before entering state, empty/`NULL` results skip the LLM, and out-of-scope queries never invent answers.
- **Live Audit & Telemetry (`src/audit_db.py`):** Tracks every allowed/blocked query per tenant, enforced SQL, latency, tokens, and separated `Gemini Cost` / `Groq Cost`.

## Quick Start & Auth Setup
```bash
pip install -r requirements.txt
cp .env.example .env
```

### 1. Generate an API Key (or Mint a JWT)
```bash
# Generate a random API key and its SHA-256 hash for API_KEYS_JSON:
python -m src.auth gen-key chennai_hotels

# Or mint an HS256 JWT (requires JWT_SECRET in .env):
python -m src.auth mint-jwt hospital_alpha --sub auditor-1 --ttl 3600
```

### 2. Start the Server & Call the API
```bash
python -m uvicorn app:app --host 127.0.0.1 --port 8001
```
Call any endpoint with a `Bearer` header:
```bash
curl -H "Authorization: Bearer <YOUR_TOKEN>" http://127.0.0.1:8001/api/me
curl -X POST http://127.0.0.1:8001/api/chat/stream \
  -H "Authorization: Bearer <YOUR_TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{"question":"Which hotels are available in Chennai?"}'
```

### 3. Run Tests
```bash
pytest -v
```
