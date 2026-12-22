# YourIT Real-Time Multi-Tenant Database Agent

Enterprise, zero-trust, multi-tenant **Real-Time Database Chat Agent** built with **LangGraph**, **FastAPI + SSE**, **sqlglot AST Guardrails**, **SQLite (`?mode=ro`) / PostgreSQL (`asyncpg`)**, and **Gemini 2.5 Flash / Groq** failover.

> **Voice Status:** Voice input (`SpeechRecognition`) and neural TTS (`edge-tts` `/api/tts`) are implemented in `static/index.html` and `app.py`, and are currently paused in the UI via `VOICE_ENABLED = false`.

## Key Features
- **Zero-Trust AST SQL Guardrail (`src/sql_guard.py`):** Enforces `SELECT`-only queries, blocks `SELECT *`, `UNION`/`INTERSECT`/`EXCEPT`, `1=1` tautologies, and PII/PHI columns, and deterministically injects `tenant_id` + `forced_filters` across all tables and `JOIN`s with `LIMIT 50`.
- **Policy-Driven Gatekeeper & Dynamic Schema Discovery (`src/governance.py`):** Introspects live tables/columns on every query, auto-discovers new non-sensitive `domain_prefixes` tables, and handles dropped tables gracefully.
- **Strict DB-Only Grounding (`src/db_graph.py`):** Zero-hallucination answer synthesis; empty/`NULL` results skip the LLM and out-of-scope queries never invent answers.
- **Live Audit & Telemetry (`src/audit_db.py`):** Tracks every allowed/blocked query, enforced SQL, latency, tokens, and separated `Gemini Cost` / `Groq Cost`.

## Quick Start
```bash
pip install -r requirements.txt
# Add GEMINI_API_KEY (and optional GROQ_API_KEY / DATABASE_URL) to .env
python -m uvicorn app:app --host 127.0.0.1 --port 8001
```
Open `http://127.0.0.1:8001` in your browser. See [`docs/REALTIME_DB_AGENT_ARCHITECTURE.md`](docs/REALTIME_DB_AGENT_ARCHITECTURE.md) for the full block diagram and reviewer walkthrough.
