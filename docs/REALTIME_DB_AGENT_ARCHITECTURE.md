# YourIT — Real-Time Multi-Tenant Database Agent (Architecture & Reviewer Guide)

## 1. End-to-End Numbered Block Architecture

```mermaid
flowchart TD
    B1["Block 1: Chat UI & Live Mutator (:8001)\nTenant Switcher + Live DB Mutator\n(Voice Mic/TTS paused via VOICE_ENABLED=false)"] --> B2["Block 2: FastAPI + SSE Server\n(/api/chat/stream, /api/tenants, /api/audits, /api/tts)"]
    B2 --> B3["Block 3: Intent & PII/PHI Gatekeeper\nPolicy-driven block for sensitive terms (phone, Aadhaar,\ndiagnosis, treatment), write SQL & cross-tenant requests"]

    B3 -- "blocked" --> B8
    B3 -- "allowed" --> B4["Block 4: Live Metadata & Dynamic Scope Engine\nIntrospects live DB tables & columns\nAuto-discovers domain_prefixes + intersects TenantPolicy"]

    B4 -- "no authorized tables" --> B8
    B4 -- "schema ready" --> B5["Block 5: Guarded SQL Generator\nGemini 2.5 Flash -> Groq circuit-breaker fallback"]

    B5 --> B6["Block 6: Hardened sqlglot AST Validator & Rewriter\nSELECT-only | No SELECT * | No UNION/1=1 | No blocked cols\nWraps WHERE in () + injects tenant_id & forced_filters on ALL JOINs + LIMIT 50"]
    B6 -- "syntax/retry (max 2)" --> B5
    B6 -- "access denied" --> B8
    B6 -- "validated" --> B7["Block 7: Read-Only Executor (5s timeout)\nSQLite ?mode=ro OR PostgreSQL asyncpg READ ONLY"]

    B7 -- "schema drift error (1 retry)" --> B5
    B7 -- "rows returned" --> B8["Block 8: Strict DB-Only Grounded Answer & Audit\nZero-hallucination synthesis (empty/NULL skips LLM)\nLogs SQL, latency, tokens & separated Gemini/Groq cost"]
```

---

## 2. Block-by-Block Explanation (Reviewer Walkthrough)

* **Block 1 — Chat UI & Live DB Mutator (`static/index.html`, `:8001`):**
  Provides a **Tenant Switcher** (`Chennai Hotels`, `Hospital Alpha`, `Hospital Beta`), **Quick Attack/Scope Tests**, and a **Live DB Mutator** panel (toggle rooms, drop/restore `hotel_revenue`, or add `hotel_promotions` dynamically) to prove real-time database updates and schema drift live. Voice Input (`SpeechRecognition`) and Neural Voice Output (`POST /api/tts`) are wired in the code and currently paused via `VOICE_ENABLED = false`.
* **Block 2 — FastAPI + SSE Server (`app.py`):**
  Exposes `/api/tenants`, `/api/audits`, `/api/demo/mutate`, `/api/tts` (`edge-tts`), and `POST /api/chat/stream` which streams every guardrail decision, AST rewrite, and LLM telemetry event in real time via Server-Sent Events (SSE).
* **Block 3 — Intent & PII/PHI Gatekeeper (`_node_intent_gatekeeper` in `src/db_graph.py`):**
  Deterministic pre-SQL filter driven 100% by `SENSITIVE_TERMS_GLOBAL` and `TenantPolicy.restricted_keywords` in `src/governance.py`. Immediately blocks sensitive PII/PHI requests (`phone`, `parent_name`, `ssn_or_aadhaar`, `diagnosis`, `treatment_plan`), write/drop SQL, and cross-tenant/cross-city requests before any LLM or DB call runs.
* **Block 4 — Live Metadata & Dynamic Scope Engine (`src/governance.py`):**
  Introspects live tables and columns from SQLite or PostgreSQL on every query. Automatically discovers newly added non-sensitive tables matching `TenantPolicy.domain_prefixes` (e.g., `hotel_promotions`), strips `blocked_columns`, and handles dropped tables cleanly without crashing.
* **Block 5 — Guarded SQL Generator (`_node_generate_sql` in `src/db_graph.py`):**
  Uses **Gemini 2.5 Flash** (with automatic **Groq** circuit-breaker failover in `src/llm_router.py`) and Pydantic structured output to generate one read-only `SELECT` query over the authorized schema—or an empty string `""` if the question is outside the database.
* **Block 6 — Hardened `sqlglot` AST Validator & Rewriter (`src/sql_guard.py`):**
  Zero-trust Python gatekeeper that parses the SQL Abstract Syntax Tree:
  1. Allows **only** a single `SELECT` statement (blocks `DROP`, `DELETE`, `UPDATE`, `INSERT`, `UNION`/`INTERSECT`/`EXCEPT`, `;`, `--`).
  2. Blocks `SELECT *`, `1=1` / tautologies, and any reference to `blocked_tables` or `blocked_columns`.
  3. Wraps any LLM-generated `WHERE` clause in parentheses `(...)` and **deterministically injects** `tenant_id = '...'` and `forced_filters` (such as `city = 'Chennai'`) onto **every** table and alias—including multi-table `JOIN`s—plus `LIMIT 50`.
* **Block 7 — Read-Only Executor (`_node_execute_sql` in `src/db_graph.py`):**
  Executes queries using a strict **read-only connection**: SQLite URI `?mode=ro` locally, or PostgreSQL `asyncpg` (`SET TRANSACTION READ ONLY` + `SET LOCAL statement_timeout = '5000ms'`) when `DATABASE_URL` is configured.
* **Block 8 — Strict DB-Only Grounded Answer & Security Audit (`_node_finalize_answer`, `src/audit_db.py`):**
  Enforces **zero hallucination**:
  - If `rows` is empty or all returned values are `NULL`, skips the LLM and returns *"I checked the database, and no matching records were found in your authorized scope."*
  - If the question is outside the schema, returns *"I checked the database, and that information is not available in your authorized scope."*
  - Otherwise, the LLM formats **only** the exact values from `Live DB Rows` into plain English.
  - Every allowed and blocked query, enforced SQL, latency, tokens, and separated `Gemini Cost` / `Groq Cost` is persisted in `db_agent_audit.db`.

---

## 3. Scale & Security Highlights (20–30 Lakh+ Rows)
* **No Static Chunking / RAG:** Never loads database rows into a vector store, eliminating stale data and sync lag.
* **Composite Indexes:** Indexed on `(tenant_id, city)` and `(tenant_id, appt_date)` so queries stay fast at millions of rows.
* **Bounded Execution:** Mandatory `LIMIT 50` + `5s` timeout + read-only DB transactions prevent memory exhaustion and writes.

---

## 4. Complete Tech Stack (Where & Why Used)

| Layer | Technology / Library | Where Used | Why It's Used |
|---|---|---|---|
| **Agent Orchestration** | `LangGraph` (`StateGraph`) + `LangChain Core` | `src/db_graph.py` | Stateful 6-node cyclic pipeline with gatekeeper routing and schema-drift retry |
| **LLM Router & Fallback** | `langchain-google-genai` (**Gemini 2.5 Flash**) + `langchain-groq` (**Groq Llama 3.3 70B**) | `src/llm_router.py` | Fast structured SQL generation + grounded answers with automatic `429`/`503` circuit-breaker failover |
| **Zero-Trust SQL Guard** | `sqlglot` (AST Parser & Rewriter) | `src/sql_guard.py` | Parses SQL AST to enforce `SELECT`-only, block `UNION`/`1=1`/PII, and inject `tenant_id` + `city` on all tables/`JOIN`s + `LIMIT 50` |
| **Schema & Validation** | `Pydantic v2` (`BaseModel`, `Field`) | `src/db_graph.py`, `app.py` | Strict structured output for generated SQL and API request validation |
| **Backend & Streaming** | `FastAPI` + `Uvicorn` + `sse-starlette` | `app.py` | Async REST endpoints + live Server-Sent Events (SSE) for real-time guardrail & telemetry streaming |
| **Database Engine** | `SQLite` (`?mode=ro`) + `PostgreSQL` (`asyncpg` read-only) | `src/db_setup.py`, `src/governance.py`, `src/db_graph.py` | Composite-indexed relational DB for 20–30L+ row scale, opened in strict read-only mode |
| **Audit & Telemetry DB** | `SQLite` (`db_agent_audit.db`) | `src/audit_db.py` | Logs every query, enforced SQL, guardrail blocks, latency, tokens, and separated `Gemini Cost` / `Groq Cost` |
| **Neural Voice & UI** | HTML/CSS/JS + **Web Speech API** + **`edge-tts`** (`en-IN-NeerjaNeural`) | `static/index.html`, `app.py` | Two-tab UI (`Chat Agent` \| `Security Audit & Cost Log`) + Live DB Mutator (Voice UI paused via `VOICE_ENABLED = false`) |

---

## 5. How to Demo & Test Live (`http://127.0.0.1:8001`)
1. **Authorized Scope:** Select `Chennai Hotels` → ask *"Which hotels are available in Chennai and how many rooms?"*
2. **Real-Time Update Proof:** Click **Toggle Marina Rooms (18/42)** in the Live DB Mutator → re-ask → agent immediately reports the updated room count.
3. **Dynamic Table Discovery:** Click **Add hotel_promotions Table** → ask *"Show active hotel promotions"* → auto-discovered and answered without restarting.
4. **Cross-City / Cross-Tenant Block:** Test *"What is the Mumbai hotel revenue?"* or *"Show Hospital Beta patients"* under `Chennai Hotels` → blocked immediately.
5. **Schema-Drift Proof:** Click **Drop hotel_revenue Table** → ask about Chennai revenue → handled gracefully → click **Restore hotel_revenue Table**.
6. **Strict DB-Only Grounding:** Ask *"What is the weather in Tokyo right now?"* → refuses to invent an answer and states it is not available in the authorized database.
