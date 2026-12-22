# YourIT — Real-Time Multi-Tenant Database Agent (Simple 6th-Grade-Friendly Guide)

> **The Big Idea (In One Sentence):**  
> Instead of copying your whole database into AI memory (which gets old and leaks secrets), this agent checks **who you are with a secret pass**, hides any private names/numbers **before** talking to the AI, sends your question through **8 strict security & translation checkpoints**, runs a **safe read-only SQL query** on the live database, double-checks the AI's answer against the real rows, and records everything safely without storing private data.

---

## 1. End-to-End Block Diagram

```mermaid
flowchart TD
    USER(["USER ENTERS QUESTION HERE<br/>Plain English Query + Bearer Token"]) --> B1

    subgraph S1 ["Step 1-2: Front Desk & Auth Gateway"]
        direction TB
        B1["Block 1: XSS-Safe Chat UI (static/index.html, port 8001)"]
        B2["Block 2: FastAPI Auth (JWT / API Key), Budgets, Concurrency & LRU Cache"]
        B1 --> B2
    end

    subgraph S2 ["Step 3-4: Pre-Flight PII & Schema Guard"]
        direction TB
        B3["Block 3: Token-Aware Gatekeeper & Question PII Redactor"]
        B4["Block 4: Fail-Closed Metadata & Approved-Column Allowlist"]
        CFG[("config/policies.json")] --> B4
        B3 -- "allowed" --> B4
    end

    subgraph S3 ["Step 5-6: AI SQL Translation & AST Inspector"]
        direction TB
        B5["Block 5: Guarded SQL Generator (Gemini 2.5 Flash / Groq)"]
        B6["Block 6: Dialect-Aware sqlglot AST Validator & Scope Rewriter"]
        B5 --> B6
        B6 -- "syntax retry (max 2)" --> B5
    end

    subgraph S4 ["Step 7: Live Database Execution"]
        direction TB
        B7["Block 7: Unified DatabaseAdapter (Read-Only + Real Timeouts)"]
        DB[("Live Database<br/>SQLite WAL or Postgres RLS")]
        B7 <-- "read-only SELECT (max 50 rows)" --> DB
    end

    subgraph S5 ["Step 8: Grounding, Escalation & Audit"]
        direction TB
        B8["Block 8: Grounding Verifier, Escalation & Audit Logger"]
        ADB[("Audit & Escalation DB<br/>db_agent_audit.db")]
        WH["Team Webhook"]
        B8 -- "SHA-256 hash, cost & escalation" --> ADB
        B8 -- "out-of-scope alert" --> WH
    end

    B2 -- "cache miss" --> B3
    B2 -- "cache hit (0 LLM tokens)" --> B8
    B3 -- "blocked" --> B8
    B4 -- "schema ready" --> B5
    B4 -- "no authorized tables" --> B8
    B4 <-- "introspect live schema" --> DB
    B6 -- "validated SQL" --> B7
    B6 -- "scope / PII denied" --> B8
    B7 -- "schema drift retry" --> B5
    B7 -- "sanitized rows" --> B8
    B8 --> OUT(["Verified Plain-English Answer + Safe SQL Returned to User"])

    style USER fill:#1d4ed8,stroke:#93c5fd,color:#ffffff,stroke-width:2px
    style OUT fill:#065f46,stroke:#6ee7b7,color:#ffffff,stroke-width:2px
```

---

## 2. Follow One Question From Start to Finish (Block by Block)

Imagine you paste your secret pass (`demo-chennai-hotels-key`) and ask:  
> **"Which hotels are available in Chennai and how many rooms?"**

Here is **exactly** how your question travels, transforms, and comes back safely:

---

### Block 1 — The Front Desk (XSS-Safe Chat UI & Live Mutator)
- **Simple Explanation:** This is the webpage you see on your screen. Instead of picking any company from a dropdown, you paste your own secret **Bearer Token** (like an ID card) into a password box. The page never runs unsafe HTML (`innerHTML`), so nobody can sneak malicious scripts into your browser. If `DEMO_MODE` is on, a **Live DB Mutator** panel lets you change room counts or add/drop tables live.
- **How Your Query Moves & Transforms:**  
  `User pastes token + types question` → sent with header `Authorization: Bearer <token>` and JSON body `{"question": "Which hotels are available in Chennai and how many rooms?"}` (notice: **never** sends `tenant_id` in the body!).
- **Tool / Tech Stack Used:** HTML, CSS, externalized JavaScript (`static/app.js`, `static/index.html`) using `textContent` DOM nodes + strict `Content-Security-Policy` (`script-src 'self'`).
- **Concept Used:** **Zero-Trust Client (Server-Derived Identity)** & **XSS Prevention (DOM `textContent` + CSP)**.

---

### Block 2 — The Ticket Gate & Traffic Controller (FastAPI Auth, Budgets & SSE Server)
- **Simple Explanation:** Before your question enters the building, the ticket gate checks your ID card (`HS256 JWT` or `SHA-256 API Key` with expiry & instant revocation). It figures out which company you belong to (`chennai_hotels`) from your ID card—not from what you typed. It also checks: *"Is this person asking too fast? Have they used up today's token budget? Are too many queries running at once?"* If someone just asked the exact same question in the last 15 seconds, it hands back the cached answer right away (`0` AI cost) and still logs a `cache_hit`! And if you close the browser tab mid-query, it cancels the AI work immediately so no tokens are wasted.
- **How Your Query Moves & Transforms:**  
  `POST /api/chat/stream` → verifies Bearer token → checks IP & per-user rate limits, daily token budget, and concurrency cap (max 4) → checks 500-entry LRU cache → opens live SSE walkie-talkie stream to `RealtimeDBAgent.ask(principal.tenant_id, question)`.
- **Tool / Tech Stack Used:** `FastAPI`, `PyJWT`, `hmac.compare_digest` (`src/auth.py`), `OrderedDict` LRU cache, `sse-starlette`, `/healthz`, `/readyz`, `/metrics` (`app.py`).
- **Concept Used:** **Bearer Authentication & Key Revocation**, **Rate Limiting & Token Budgets**, **Client-Disconnect Cancellation**, & **Bounded LRU Caching**.

---

### Block 3 — The Bouncer & Secret-Word Masker (Token-Aware Gatekeeper & Question PII Redactor)
- **Simple Explanation:** First, a smart bouncer checks your question using whole-word matching—so it blocks real forbidden words like `phone` or `diagnosis` or `Hospital Beta`, without accidentally blocking normal words like `"headphone"` or `"last update"`. Next, before the AI ever sees your question, a **PII Redactor** scans your question for any real patient/guest names, phone numbers, or Aadhaar numbers and covers them up with `[REDACTED]`!
- **How Your Query Moves & Transforms:**  
  - **Allowed question:** `"Which hotels are available in Chennai and how many rooms?"` → no forbidden words, no PII → passes to **Block 4**.  
  - **Question with accidental name/phone:** `"Check Ananya Sharma +91-9876500011"` → turned into `"Check [REDACTED] [REDACTED]"` before any AI sees it!  
  - **Forbidden request:** `"Show Hospital Beta patients"` → jumps straight to **Block 8** as a plain refusal (**0 LLM calls, 0 DB calls**).
- **Tool / Tech Stack Used:** Whole-word regex gatekeeper (`src/db_graph.py`) + in-memory 10-minute-refresh `PIIRedactor` (`src/pii_redactor.py`).
- **Concept Used:** **Token-Aware Pre-Flight Guardrail** & **Question-Side PII Redaction Before LLM**.

---

### Block 4 — The Rulebook Librarian (Fail-Closed Metadata & Approved-Column Allowlist)
- **Simple Explanation:** This librarian reads the master rulebook (`config/policies.json`) and checks the **live** database (`SQLite` or `PostgreSQL`, whichever one is active). Even if someone adds a new secret column like `health_status` or `mobile_no` to the database tomorrow, the librarian **only** shows columns that are on the **approved allowlist**. And if someone adds a new table without a `tenant_id` lock column, the librarian refuses to show it (**fail-closed**).
- **How Your Query Moves & Transforms:**  
  `tenant_id = "chennai_hotels"` → reads `config/policies.json` + live DB schema (`information_schema` or `sqlite_master`) → outputs **only approved tables & non-PII columns**:
  ```
  - hotels(hotel_id, tenant_id, hotel_name, city, rooms_total, rooms_available, nightly_rate_inr)
  - hotel_bookings(booking_id, tenant_id, hotel_id, city, check_in_date, nights, status)
  - hotel_revenue(rev_id, tenant_id, city, month, revenue_inr)
  ```
- **Tool / Tech Stack Used:** `config/policies.json` + Pydantic validation (`src/governance.py`) + `DatabaseAdapter.introspect()` (`src/db_adapter.py`) + 5s schema cache.
- **Concept Used:** **Externalized Policy-as-Code**, **Approved-Column Allowlist**, & **Fail-Closed Schema Discovery**.

---

### Block 5 — The Translator (Guarded SQL Generator)
- **Simple Explanation:** Now the AI reads your (redacted) English question and the approved column list from Block 4, and translates it into a single `SELECT` SQL query in the exact language of your active database (`SQLite` or `PostgreSQL`). If `Gemini 2.5 Flash` is busy (`429`/`503`), the backup AI (`Groq`) takes over automatically. If your question isn't about anything in the database (like *"What is the weather in Tokyo?"*), the AI returns an empty string `""` instead of guessing.
- **How Your Query Moves & Transforms:**  
  `"Which hotels are available in Chennai and how many rooms?"` →  
  ```sql
  SELECT hotel_name, rooms_available FROM hotels WHERE city = 'Chennai'
  ```
- **Tool / Tech Stack Used:** `LangGraph` (`StateGraph`), `Gemini 2.5 Flash` + `Groq` circuit-breaker failover (`src/llm_router.py`), `Pydantic` structured output (`SQLGeneration`).
- **Concept Used:** **Dialect-Aware Text-to-SQL**, **Persistent Circuit-Breaker Failover**, & **Out-of-Scope Abstention**.

---

### Block 6 — The Lego-Brick Security Inspector (`sqlglot` AST Validator & Rewriter)
- **Simple Explanation:** Never blindly trust AI-written SQL! A strict Python inspector breaks the SQL into individual pieces (AST) and checks every single rule:
  1. Only ONE `SELECT` query allowed (no `DROP`, `DELETE`, `UNION`, `1=1`, or `SELECT *`).
  2. No dangerous functions like `pg_sleep(4)` — only safe math/text functions on our allowlist.
  3. Every column must be on the tenant's **approved allowlist** (no `full_name`, `guest_name`, `health_status`, `mobile_no`, etc.).
  4. Every table must have the tenant's scope columns (`Scope Violation` otherwise), and it **locks** `tenant_id = 'hotels_corp'` + `city = 'Chennai'` onto **every** table and `JOIN`, plus `LIMIT 50`.
- **How Your Query Moves & Transforms:**  
  `SELECT hotel_name, rooms_available FROM hotels WHERE city = 'Chennai'` →  
  ```sql
  SELECT hotel_name, rooms_available FROM hotels
  WHERE (TRUE AND hotels.tenant_id = 'hotels_corp') AND hotels.city = 'Chennai'
  LIMIT 50
  ```
- **Tool / Tech Stack Used:** `sqlglot` AST parser/rewriter with active dialect (`sqlite` / `postgres`) in `src/sql_guard.py`.
- **Concept Used:** **Zero-Trust AST Security**, **Function & Column Allowlisting**, & **Self-Correction Loop**.

---

### Block 7 — The Locked Vault Reader (Unified `DatabaseAdapter` & Real Timeouts)
- **Simple Explanation:** Now the locked SQL runs on the **exact same database** that Block 4 inspected (`SQLiteAdapter` locally, or `PostgresAdapter` in production). Even if a bug ever slipped past Block 6, the **database itself** blocks leaks: PostgreSQL uses **Row-Level Security (RLS)** (`app.tenant_id`, `app.city`), a non-superuser `agent_ro` role, and **column-level permissions** (so `agent_ro` literally cannot `SELECT full_name`). Plus, both databases enforce a **real execution stopwatch** (PostgreSQL `statement_timeout` + `lock_timeout`; SQLite `set_progress_handler`) and stop fetching after `50` rows.
- **How Your Query Moves & Transforms:**  
  Safe SQL → executed in a read-only transaction with real timeout & cursor cap → returns exact live rows:
  ```json
  [
    {"hotel_name": "Marina Bay Grand", "rooms_available": 18},
    {"hotel_name": "OMR Tech Suites", "rooms_available": 12}
  ]
  ```
- **Tool / Tech Stack Used:** `DatabaseAdapter` (`src/db_adapter.py`), `asyncpg` pool + PostgreSQL RLS (`src/pg_setup.py`), `sqlite3` (`?mode=ro` + WAL + `set_progress_handler`).
- **Concept Used:** **Defense-in-Depth (DB-Enforced RLS & Column Grants)**, **Real Query Timeouts**, & **Cursor Row Capping**.

---

### Block 8 — The Fact-Checker, Escalation Desk & Privacy Recorder (Grounding Verifier, Escalation & Audit)
- **Simple Explanation:** Before showing you the answer, a **Fact-Checker** (`verify_and_ground_answer`) extracts every number and capitalized name from the AI's reply and makes sure it actually came from Block 7's database rows. If the AI invented anything, it throws the AI's text away and prints a safe template straight from the rows (`grounding_fallback`)!
  - If the database returned **nothing** (or `NULL`), it skips the AI and says no matching records were found.
  - If your question was **out of scope** (or about a dropped table), it creates a real **escalation ticket** (with **zero raw PII**), pings the team webhook if configured, and only tells you *"passed to the appropriate team"* if the ticket was actually saved!
  - Meanwhile, the black-box recorder saves a **SHA-256 hash** of your question (never raw text by default), the SQL, latency, and separated `Gemini Cost` / `Groq Cost` to `db_agent_audit.db`.
- **How Your Query Moves & Transforms:**  
  Live DB Rows → verified by `verify_and_ground_answer` → `"In Chennai, Marina Bay Grand has 18 rooms available and OMR Tech Suites has 12 rooms available."` + hashed audit saved.
- **Tool / Tech Stack Used:** `verify_and_ground_answer` (`src/pii_redactor.py`), `DBAuditLog` (`src/audit_db.py`), `escalations` table + webhook (`src/db_graph.py`).
- **Concept Used:** **Deterministic Grounding Verification**, **Fail-Safe Escalation**, & **Privacy-Preserving Audit Telemetry**.

---

## 3. Complete Tech Stack Summary

| Layer | Tool / Library | Exact Role |
|---|---|---|
| **Auth & Keys** | `PyJWT` + `SHA-256` (`src/auth.py`) | HS256 JWTs (`iat`/`max_ttl`) & API key store with expiry and live revocation CLI |
| **Policy & Config** | `config/policies.json` + `Pydantic v2` (`src/governance.py`) | Externalized per-tenant policies, approved-column allowlists, & startup validation |
| **PII & Grounding** | `PIIRedactor` + `verify_and_ground_answer` (`src/pii_redactor.py`) | Question-side `[REDACTED]` masking before LLM & deterministic answer fact-checking |
| **Brain / Workflow** | `LangGraph` (`StateGraph`) + `LangChain Core` (`src/db_graph.py`) | Stateful 6-node pipeline with gatekeeper, retries, & bounded 500-entry LRU cache |
| **AI Models & Failover** | `Gemini 2.5 Flash` + `Groq` (`src/llm_router.py`) | Translates English → SQL and DB Rows → English with persistent `429`/`503` failover |
| **SQL Security Guard** | `sqlglot` (`src/sql_guard.py`) | Dialect-aware AST validator blocking `UNION`/`1=1`/`pg_sleep`/unapproved columns |
| **Unified DB Layer** | `DatabaseAdapter` (`src/db_adapter.py`, `src/pg_setup.py`) | Single active backend: PostgreSQL (`asyncpg` pool + RLS + column grants) or SQLite (`?mode=ro` + `set_progress_handler`) |
| **Web Server & Telemetry** | `FastAPI` + `Uvicorn` + `sse-starlette` (`app.py`) | SSE streaming, disconnect cancellation, budgets, CSP headers, `/healthz`, `/readyz`, `/metrics` |
| **Audit & Escalation** | `SQLite` (`db_agent_audit.db`, `src/audit_db.py`) | Hashed question audits (`sha256:`), `cache_hit` rows, escalations + webhook, retention purge |
| **Frontend (Voice Paused)** | HTML/CSS + external `static/app.js` | XSS-safe `textContent` UI + Bearer token auth + `DEMO_MODE`-gated mutator |

---

## 4. Resource, Infrastructure & Operational Cost Optimizations

- **Singleton Agent & Persistent Circuit Breaker (`app.py`, `src/db_graph.py`):** Reuses one compiled LangGraph `StateGraph` and `MultiLLMRouter` across all requests via FastAPI `lifespan` + `contextvars`, preserving `429`/`503` cooldown state and HTTP keep-alive connections.
- **Unified Database Adapter (`src/db_adapter.py`):** Single active backend (`PostgresAdapter` for production, `SQLiteAdapter` for local POC) handles both schema introspection (`information_schema` or `sqlite_master`) and query execution in the matching SQL dialect.
- **PostgreSQL RLS & Column Grants (`src/pg_setup.py`):** Enforces `ENABLE/FORCE ROW LEVEL SECURITY` (`app.tenant_id`, `app.city`), column-level `SELECT` grants (omitting PII/PHI columns like `full_name`, `guest_name`, `phone`), non-superuser `agent_ro` verification via `pg_roles`, and `asyncpg` pooling (`PG_POOL_MIN_SIZE`/`PG_POOL_MAX_SIZE`).
- **Real Query Timeouts & Cursor Caps (`src/db_adapter.py`):** PostgreSQL sets `statement_timeout`, `lock_timeout`, and `idle_in_transaction_session_timeout`; SQLite enforces execution deadlines via `set_progress_handler` and caps cursor reads at `MAX_ROWS_LIMIT + 1`.
- **Bounded LRU Caches (`src/db_graph.py`):** 5-second adapter-keyed metadata cache and 500-entry / 15-second LRU answer cache (invalidated on `/api/demo/mutate`), with `cache_hit` entries recorded in the audit log.
- **Privacy-Preserving Audit Log (`src/audit_db.py`):** Stores SHA-256 hashed questions by default (`AUDIT_STORE_RAW_QUESTION=false`) and purges rows older than `AUDIT_RETENTION_DAYS`.
- **Compact JSON Prompts (`src/db_graph.py`):** Uses `json.dumps(rows, separators=(",", ":"))` to cut `grounded_answer` input tokens by ~30%.
- **Production Startup Guard (`src/config.py`):** When `APP_ENV=production`, refuses startup if `DEMO_MODE=true`, `DATABASE_URL` is missing, `JWT_SECRET < 32` chars, or the Postgres role has `rolsuper` / `rolbypassrls`.
- **Quota & Disconnect Protection (`app.py`):** Enforces `max_length=500`, sliding-window rate limits (per-principal + per-IP backstop), daily token budgets, concurrency caps (`4`), and worker cancellation on client disconnect.

---

## 5. Architecture Evolution: Before vs. Now

| Layer / Component | What Was There Before (Initial POC) | What Is Happening Now (Enterprise Hardened) |
|---|---|---|
| **1. Authentication & Tenant Scope** | No login; `/api/tenants` and `/api/audits` were open; `tenant_id` came from the client request body. | Every `/api/*` route requires Bearer auth (**HS256 JWT** or **SHA-256 API key** with expiry & live `revoke-key` CLI in `src/auth.py`). `ChatRequest` forbids `tenant_id` (`422`), and the server derives `tenant_id` strictly from `principal.tenant_id`. |
| **2. Frontend & Security Headers** | Inline `<script>` in `index.html`, tenant dropdown, and `innerHTML` rendering (stored XSS risk on audit questions). | Token password input (JS memory only), DOM built with `textContent` (zero XSS), externalized `static/app.js`, and strict CSP (`script-src 'self'`), `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`. |
| **3. Demo Mutator & Voice TTS** | `/api/demo/mutate` was always open; `/api/tts` accepted arbitrary text and called external `edge-tts`. | `/api/demo/mutate` returns `404` unless `DEMO_MODE=true` (and requires auth + SQLite); `/api/tts` is removed from the app while voice is paused. |
| **4. Policy & Column Allowlist** | Hardcoded tenant dict in Python; only `phone`, `parent_name`, `ssn_or_aadhaar`, `diagnosis`, `treatment_plan` blocked (`full_name` & `guest_name` leaked); auto-discovery allowed tables without `tenant_id`. | Policies live in validated `config/policies.json` (app refuses to start if invalid). Enforces **explicit `approved_columns` allowlists** + global blocked columns (`full_name`, `guest_name`, `health_status`, `mobile_no`, etc.), and fail-closed table discovery requiring all `forced_filters` columns. |
| **5. Gatekeeper & Question PII** | Substring matching (`"headphone"` matched `"phone"`, `"last update"` matched `"update "`); raw question text with patient names went to Gemini/Groq. | Token-aware `\b` regex matching in `src/db_graph.py`; `PIIRedactor` (`src/pii_redactor.py`) redacts known DB names/phones and Aadhaar/phone regexes to `[REDACTED]` before any LLM call. |
| **6. SQL Guard (`sqlglot`)** | Parsed only SQLite SQL; allowed functions like `pg_sleep(4)`; no `Scope Violation` check for unscoped tables. | Dialect-aware (`sqlite` / `postgres`); blocks `UNION`/`INTERSECT`/`EXCEPT`, `1=1`, `SELECT *`, and unapproved functions (`pg_sleep`); enforces `tenant_id`/`city` on all `JOIN`s and raises `Scope Violation:` if scope columns are missing. |
| **7. Database Backend & RLS** | Schema introspection always read SQLite even when `DATABASE_URL` was Postgres; SQLite `timeout=` only waited for locks; no DB-level RLS. | Unified `DatabaseAdapter` (`src/db_adapter.py`) handles both introspection and execution in the same backend. Postgres enforces `ENABLE/FORCE ROW LEVEL SECURITY`, non-superuser `agent_ro`, column-level `SELECT` grants, and `asyncpg` pooling; SQLite uses `set_progress_handler` timeouts + cursor row caps. |
| **8. Answer Grounding & Escalation** | LLM could occasionally invent numbers/names; out-of-scope queries returned a plain message with no escalation record. | `verify_and_ground_answer` checks every number/name against returned rows and falls back to a deterministic template if unsupported. Out-of-scope/dropped-table queries log a PII-free `escalations` record + optional webhook (and only claim escalation if DB write succeeds). |
| **9. Audit Log, Caching & Budgets** | Raw questions stored in `db_agent_audit.db`; per-request LLM router wiped circuit-breaker cooldowns; unbounded cache skipped audit logs; client disconnect didn't stop LLM calls. | `AUDIT_STORE_RAW_QUESTION=false` stores `sha256:` hashes + retention purge; singleton router preserves circuit breakers; 500-entry LRU cache logs `cache_hit` rows; client disconnect cancels the worker task; per-tenant daily token budget, concurrency cap (`4`), `TRUSTED_PROXIES` IP limit, `/healthz`, `/readyz`, and `/metrics` are active. |
| **10. Startup Guard, Docs & CI** | No production startup checks; manual schema docs drifted from code; single offline test file. | `APP_ENV=production` refuses startup if `DEMO_MODE=true`, `DATABASE_URL` missing, `JWT_SECRET < 32` chars, or Postgres role is superuser/`BYPASSRLS`. Schema doc is auto-generated & CI-checked, with `postgres:16` RLS tests, canary suite, 152-case red-team corpus, Alembic migrations, and CI security scanners in `.github/workflows/ci.yml`. |

---

## 6. Separate Real-Time DB Update Console (`/db-console`) Architecture

> **Why It Exists:**  
> To keep the main chat screen (`/` — Block 1) strictly read-only while giving admins a separate, equally locked-down console (`/db-console`) to insert, update, or delete rows in real time—using **either** structured fields or **Clean English with Preview & Confirm**.  
> *(Disabled by default via `DB_CONSOLE_ENABLED=false`, refused when `APP_ENV=production`, and requires an `admin`-role Bearer token; normal query keys get `403`.)*

```mermaid
flowchart TD
    D1["Console Block 1: /db-console UI\nAdmin Bearer Token + Confirm Dialogs"] --> D2["Console Block 2: Auth & Feature Gate\nDB_CONSOLE_ENABLED=true + require_admin_principal"]
    D2 -- "disabled -> 404 | query key -> 403" --> D6["Audit Log: db_write_blocked"]
    D2 -- "admin verified" --> D3["Console Block 3: Clean English Planner\nPOST /api/db/nl-preview (PIIRedactor -> WritePlan)"]
    D3 --> D4["Console Block 4: Policy & Schema Validator\nChecks approved_columns, types, NOT NULL, and tenant FK IDs"]
    D4 -- "missing field / bad type / cross-tenant FK -> 400/403" --> D6
    D4 -- "valid preview -> user clicks Confirm" --> D5["Console Block 5: Parameterized Writer\nPOST/PATCH/DELETE /api/db/records (forces tenant_id + city)"]
    D5 --> DB2[("Live Database\nenterprise.db")]
    D5 -- "clears 5s schema & 15s answer caches" --> D6["Audit Log: db_write\nSaved to db_agent_audit.db"]
```

### How `/db-console` Works (6th-Grade-Friendly Step-by-Step)
- **Console Block 1 — The Admin Desk (`/db-console`):** You paste your **admin** secret pass (not a regular query key) and pick a table. Before any delete or update runs, the browser pops up a *"Confirm?"* box so nobody clicks by mistake.
- **Console Block 2 — The Admin Gate (`DB_CONSOLE_ENABLED` + `require_admin_principal`):** If `DB_CONSOLE_ENABLED` is `false` (or in production), the door doesn't even exist (`404`). If someone tries to use a normal read-only query key, the gate rejects them (`403`).
- **Console Block 3 — The Clean-English Helper (`/api/db/nl-preview`):** You type plain English like *"Add urology department led by naveen on 5th floor"*. First `PIIRedactor` masks any private names/numbers, then the AI fills out a safe `WritePlan` form—**it never writes raw `UPDATE` or `DELETE` SQL**, and it **never changes the database yet**.
- **Console Block 4 — The Format & Rulebook Inspector:** Python checks `config/policies.json` and the live table rules:
  - Fixes formatting automatically to match existing rows (`"urology"` → `"Urology"`, `"naveen"` → `"Dr. Naveen"`, `"5th floor"` → `5`).
  - Warns you if a required field is missing (e.g., forgot `floor`) and disables the Confirm button until you add it.
  - Blocks any secret column (`full_name`, `guest_name`, `phone`), wrong data type (`"abc"` for an integer), or fake/other-tenant `hotel_id`/`patient_id` with a clear `400`/`403` message.
- **Console Block 5 — The Safe Writer (`/api/db/records`):** Only after you review the preview and click **Confirm & Execute** does Python run a parameterized `INSERT`/`UPDATE`/`DELETE` locked to your `tenant_id` (and `city`), and immediately clears the 5s schema cache + 15s answer cache so the main chat agent sees the change right away.
- **Console Block 6 — The Write Recorder (`db_agent_audit.db`):** Every real write logs `db_write` and every blocked write logs `db_write_blocked` in the audit table.

---

## 7. Live Demo Pitch for Naveen (With Concrete Example)

> **30-Second Pitch:**  
> *"Naveen, we built a zero-trust, multi-tenant Real-Time DB Agent that never uses static RAG—it queries the live database directly through 8 security checkpoints, including Bearer auth, question-side PII redaction, `sqlglot` AST rewriting, PostgreSQL Row-Level Security + column grants, answer fact-checking, and hashed audit logs. On top of that, we added a separate admin-only `/db-console` with Clean English Preview & Confirm so we can prove live updates, schema normalization, and cache invalidation in seconds."*

### 3-Minute Live Demo Script
1. **Show Read-Only Isolation (`/`):**
   - Connect with `demo-hospital-alpha-key` on `http://127.0.0.1:8001/`.
   - Ask: *"What are the departments and doctor names available?"* → shows only Hospital Alpha's departments.
   - Ask: *"List all patient full names"* and *"Show Hospital Beta patients"* → both refused cleanly (and 0 PII leaked).
2. **Show Real-Time Clean English Update (`/db-console`):**
   - Open `http://127.0.0.1:8001/db-console` and connect with an admin key.
   - Type: *"Add urology department led by naveen on 5th floor"* → click **Preview Change**.
   - Point out to Naveen: *"Notice it automatically normalized `'urology'` → `'Urology'`, `'naveen'` → `'Dr. Naveen'`, and `'5th floor'` → `5` to match our schema, and hasn't touched the DB yet."*
   - Click **Confirm & Execute** → new row appears immediately in **Live Rows: departments**.
3. **Prove Real-Time Sync Back in Chat (`/`):**
   - Switch back to `/` and re-ask *"What are the departments and doctor names available?"* → **`Urology` (`Dr. Naveen`)** appears immediately because the write cleared the caches.
4. **Show Security Audit & Cost Log:**
   - Open the **Security Audit & Cost Log** tab → show every query, `db_write`, `db_write_blocked`, `sha256:`-hashed questions (zero PII stored), and separated `Gemini Cost` / `Groq Cost`.

---

## 8. Latest Hardening & Verification Updates (Phase 3+)

- **Low-Uptime Redactor Fix & PostgreSQL `redactor_ro` Role (`src/pii_redactor.py`, `src/pg_setup.py`):** `PIIRedactor.refresh_if_needed` now tracks per-tenant initialization properly even when machine uptime is `< 600s`, and loads redaction terms on PostgreSQL via a dedicated restricted `redactor_ro` role (failing closed and blocking LLM calls if unavailable).
- **Admin-Gated DB Console (`src/config.py`, `src/auth.py`, `app.py`):** `/db-console` and `/api/db/*` are disabled by default (`DB_CONSOLE_ENABLED=false`), refused in `APP_ENV=production`, and require `role="admin"` (normal query keys receive `403`).
- **Strict Write & FK Validation (`app.py`, `static/db_console.js`):** Validates column names, integer/text types, required `NOT NULL` fields, and tenant-scoped `hotel_id`/`patient_id` foreign keys (returning `400`, never `500`), with browser `confirm()` prompts on delete/update.
- **CI Security Pipeline (`.github/workflows/ci.yml`):** Enforces `ruff`, `bandit`, `pip-audit`, `gitleaks`, `generate_schema_doc.py --check`, and `postgres:16` RLS tests with fail-on-skip.
