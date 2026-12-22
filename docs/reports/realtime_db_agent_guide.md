# YourIT — Real-Time Multi-Tenant Database Agent (Architecture & Guide)

## 1. End-to-End Numbered Block Architecture

```mermaid
flowchart TD
    B1["Block 1: Chat & Voice UI (:8001)\nTenant Switcher + Live DB Mutator + Mic/TTS"] --> B2["Block 2: FastAPI + SSE Server\n(/api/chat/stream)"]
    B2 --> B3["Block 3: Intent & PII/PHI Gatekeeper\nBlocks phone, parent name, Aadhaar, diagnosis,\ntreatment, write SQL & cross-tenant requests"]

    B3 -- "blocked" --> B8
    B3 -- "allowed" --> B4["Block 4: Live Metadata & Scope Engine\nIntrospects live DB tables & columns\nIntersects with TenantPolicy (handles dropped tables)"]

    B4 -- "no authorized tables" --> B8
    B4 -- "schema ready" --> B5["Block 5: Guarded SQL Generator\nGemini 2.5 Flash -> Groq fallback"]

    B5 --> B6["Block 6: sqlglot AST Validator & Rewriter\nSELECT-only | No SELECT * | No blocked cols\nInjects tenant_id + city + LIMIT 50"]
    B6 -- "syntax/retry (max 2)" --> B5
    B6 -- "access denied" --> B8
    B6 -- "validated" --> B7["Block 7: Read-Only Executor (?mode=ro, 5s timeout)\nIndexed queries for 20-30L+ row scale"]

    B7 -- "schema drift error (1 retry)" --> B5
    B7 -- "rows returned" --> B8["Block 8: Grounded Answer, TTS & Security Audit\nQuotes live DB rows only + Logs SQL/latency/tokens/cost"]
```

---

## 2. Block-by-Block Explanation

* **Block 1 — Chat & Voice UI (`static/index.html`, `:8001`):** Tenant Switcher (`Chennai Hotels`, `Hospital Alpha`, `Hospital Beta`), Voice Input/Output (Web Speech API), and Live DB Mutator.
* **Block 2 — FastAPI + SSE Server (`app.py`):** Streams guardrail checks, SQL generation, AST rewrites, and LLM telemetry live via `/api/chat/stream`.
* **Block 3 — Intent & PII/PHI Gatekeeper (`_node_intent_gatekeeper`):** Blocks sensitive columns (`phone`, `parent_name`, `ssn_or_aadhaar`, `diagnosis`, `treatment_plan`), write SQL, and cross-tenant/cross-city requests before any LLM/DB call.
* **Block 4 — Live Metadata & Scope Engine (`src/governance.py`):** Introspects live DB tables & columns dynamically and handles added/dropped tables without crashing.
* **Block 5 — Guarded SQL Generator (`_node_generate_sql`):** Uses `Gemini 2.5 Flash → Groq` to generate a single `SELECT` query over authorized columns only.
* **Block 6 — `sqlglot` AST Validator & Rewriter (`src/sql_guard.py`):** Enforces `SELECT`-only, blocks `SELECT *` & sensitive columns, and deterministically injects `tenant_id` (+ `city = 'Chennai'`) and `LIMIT 50`.
* **Block 7 — Read-Only Executor (`_node_execute_sql`):** Runs on a read-only connection (`?mode=ro`, `5s` timeout) using composite indexes for 20–30 lakh+ row scale.
* **Block 8 — Grounded Answer & Security Audit (`_node_finalize_answer`, `src/audit_db.py`):** Answers strictly from returned DB rows and logs SQL, latency, tokens, and separated `Gemini Cost` / `Groq Cost`.

---

## 3. Complete Tech Stack (Where & Why Used)
* **Orchestration:** `LangGraph` (`StateGraph`) + `LangChain Core` (`src/db_graph.py`) — cyclic 6-node pipeline with gatekeeper & schema-drift retry.
* **LLMs:** `Gemini 2.5 Flash` → `Groq` (`openai/gpt-oss-120b` / `20b` / `qwen3.8-27b`) (`src/llm_router.py`) — circuit-breaker fallback + token/cost telemetry.
* **SQL Security Guard:** `sqlglot` AST Parser (`src/sql_guard.py`) — enforces `SELECT`-only, blocks `SELECT *` & PII/PHI, injects `tenant_id` + `city` + `LIMIT 50`.
* **Validation & API:** `Pydantic v2` + `FastAPI` + `Uvicorn` + `sse-starlette` (`app.py`) — live SSE streaming.
* **Database & Audit:** `SQLite` (`?mode=ro`, PostgreSQL/Supabase-ready) with composite indexes (`src/db_setup.py`) + `db_agent_audit.db` (`src/audit_db.py`).
* **Frontend & Voice:** HTML/CSS/JS + **Web Speech API** (`static/index.html`) — 2 tabs (`Chat & Voice Agent` | `Security Audit & Cost Log`) + Live DB Mutator.
* **Why Live SQL over RAG:** Zero sync lag on real-time updates, exact `SUM`/`COUNT` aggregations across 20–30L+ rows, and deterministic column/tenant security.

---

## 4. Live Demo Checklist (`http://127.0.0.1:8001`)
1. **Authorized Query:** `Chennai Hotels` → *"Which hotels are available in Chennai and how many rooms?"*
2. **Real-Time Update:** Click **Toggle Marina Rooms (18/42)** → re-ask → sees `42` immediately.
3. **Cross-City Block:** Click **Test: Cross-City Block** → blocked cleanly.
4. **Schema Drift:** Click **Drop hotel_revenue Table** → ask about revenue → graceful out-of-scope response → click **Restore hotel_revenue Table**.
5. **PII & Tenant Isolation:** Switch to `Hospital Alpha` → test PII block & confirm only Alpha's patients appear.
