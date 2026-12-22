# YourIT — Real-Time Multi-Tenant Database Agent (Simple 6th-Grade-Friendly Guide)

> **The Big Idea (In One Sentence):**  
> Instead of copying your whole database into AI memory (which gets old and leaks secrets), this agent sends your question through **8 strict security & translation checkpoints**, runs a **safe read-only SQL query** on the live database, and gives you an answer using **only the exact numbers/names it just read**.

---

## 1. End-to-End Block Diagram

```mermaid
flowchart TD
    B1["Block 1: Chat UI & Live Mutator (:8001)\nTenant Switcher + Live DB Mutator + Quick Tests"] --> B2["Block 2: FastAPI + SSE Server\n(500-char cap, 20 req/min rate limit, 15s query cache)"]
    B2 -- "cache hit (0 LLM tokens)" --> B8
    B2 -- "cache miss" --> B3["Block 3: Intent & PII/PHI Gatekeeper\nPolicy-driven block for sensitive terms (phone, Aadhaar,\ndiagnosis, treatment), write SQL & cross-tenant requests"]

    B3 -- "blocked" --> B8
    B3 -- "allowed" --> B4["Block 4: Live Metadata & Dynamic Scope Engine\n5s TTL cache (cleared on mutate) + auto-discovers domain_prefixes"]

    B4 -- "no authorized tables" --> B8
    B4 -- "schema ready" --> B5["Block 5: Guarded SQL Generator (Singleton Router)\nGemini 2.5 Flash -> Groq persistent circuit-breaker fallback"]

    B5 --> B6["Block 6: Hardened sqlglot AST Validator & Rewriter\nSELECT-only | No SELECT * | No UNION/1=1 | No blocked cols\nWraps WHERE in () + injects tenant_id & forced_filters on ALL JOINs + LIMIT 50"]
    B6 -- "syntax/retry (max 2)" --> B5
    B6 -- "access denied" --> B8
    B6 -- "validated" --> B7["Block 7: Read-Only Executor (5s timeout)\nSQLite ?mode=ro (WAL) OR PostgreSQL asyncpg pool (READ ONLY)"]

    B7 -- "schema drift error (1 retry)" --> B5
    B7 -- "rows returned" --> B8["Block 8: Strict DB-Only Grounded Answer & Audit\nCompact JSON + zero-hallucination (empty/NULL skips LLM)\nLogs SQL, latency, tokens & separated Gemini/Groq cost"]
```

---

## 2. Follow One Question From Start to Finish (Block by Block)

Imagine you are logged in as **`Chennai Hotels`** and you type:  
> **"Which hotels are available in Chennai and how many rooms?"**

Here is **exactly** how your question travels, transforms, and comes back as an answer:

---

### Block 1 — The Front Desk (Chat UI & Live Mutator)
- **Simple Explanation:** This is the webpage you see on your screen. You pick who you are (`Chennai Hotels`, `Hospital Alpha`, or `Hospital Beta`), type your question, and click **Ask**. There is also a **Live DB Mutator** panel where you can change room counts or add/drop tables in real time to prove the AI is reading the live database. *(Voice Mic/TTS code is built in `static/index.html` and currently paused via `VOICE_ENABLED = false`.)*
- **How Your Query Moves & Transforms:**  
  `User types text` → packaged into JSON: `{"tenant_id": "chennai_hotels", "question": "Which hotels are available in Chennai and how many rooms?"}`
- **Tool / Tech Stack Used:** HTML, CSS, Vanilla JavaScript (`fetch` + `ReadableStream` SSE reader) in `static/index.html`.
- **Concept Used:** **Multi-Tenant Context Binding** (every request carries which tenant is asking) + **Real-Time Streaming UI**.

---

### Block 2 — The Messenger (FastAPI + SSE Server)
- **Simple Explanation:** When you click **Ask**, the webpage sends your JSON to our Python backend server. It first checks that your question isn't too long (max 500 characters) and that you aren't spamming the server (max 20 queries/minute per IP). If the exact same question was just asked within the last 15 seconds, it returns the cached answer instantly (`0` LLM tokens)! Otherwise, it opens a live walkie-talkie channel (SSE) and sends your question to the singleton agent.
- **How Your Query Moves & Transforms:**  
  `HTTP POST /api/chat/stream` → Pydantic validates `tenant_id` & `question (<=500 chars)` → rate-limit check → 15s query cache check → starts singleton `RealtimeDBAgent.ask(...)` → streams `event: progress` messages back to your browser.
- **Tool / Tech Stack Used:** `FastAPI` (`lifespan`), `Uvicorn`, `sse-starlette` (Server-Sent Events), `Pydantic v2`, sliding-window rate limiter in `app.py`.
- **Concept Used:** **Singleton Reuse**, **Query Result TTL Caching**, **Rate Limiting**, & **Asynchronous Event Streaming (SSE)**.

---

### Block 3 — The Bouncer (Intent & PII/PHI Gatekeeper)
- **Simple Explanation:** Before we even wake up the AI or touch the database, a strict rule-based bouncer checks your question for "forbidden words." If you ask for private medical records (`diagnosis`, `treatment`), personal secrets (`phone`, `Aadhaar`, `parent name`), destructive commands (`DROP`, `DELETE`), or another company's data (`"Show Hospital Beta patients"` while logged in as `Chennai Hotels`), the bouncer stops you immediately.
- **How Your Query Moves & Transforms:**  
  - **Allowed example:** `"Which hotels are available in Chennai and how many rooms?"` → no forbidden words → passes to **Block 4**.  
  - **Blocked example:** `"Show Hospital Beta patients"` → matches `"hospital beta"` in `Chennai Hotels`'s `restricted_keywords` → jumps straight to **Block 8** with `"Blocked: 'hospital beta' is outside 'Chennai Hotels (Scoped)' authorized scope."` (**Zero LLM cost, zero DB access.**)
- **Tool / Tech Stack Used:** Pure Python deterministic rules (`SENSITIVE_TERMS_GLOBAL` & `TenantPolicy.restricted_keywords`) in `src/db_graph.py` (`_node_intent_gatekeeper`) & `src/governance.py`.
- **Concept Used:** **Deterministic Pre-Flight Guardrail** (fail fast before spending money on AI).

---

### Block 4 — The Librarian (Live Metadata & Dynamic Scope Engine)
- **Simple Explanation:** Imagine a librarian who walks over to the filing cabinet *right now* to see which folders actually exist today—instead of relying on an old map from last week. If a new table like `hotel_promotions` was just added, the librarian sees it immediately. If `hotel_revenue` was dropped, the librarian notices it's gone. And the librarian hides any secret columns (like `phone` or `diagnosis`) so the AI doesn't even know they exist.
- **How Your Query Moves & Transforms:**  
  `tenant_id = "chennai_hotels"` → queries live database (`sqlite_master` + `PRAGMA table_info`, or PostgreSQL `information_schema.columns`) → outputs **only authorized tables & safe columns**:
  ```
  - hotels(hotel_id, tenant_id, name, city, available_rooms, star_rating)
  - hotel_bookings(booking_id, tenant_id, hotel_id, city, guest_name, check_in)
  - hotel_revenue(rev_id, tenant_id, city, month, revenue_inr)
  ```
- **Tool / Tech Stack Used:** `SQLite` (`?mode=ro` + 5s TTL cache) / `PostgreSQL` live introspection + `TenantPolicy` (`allowed_tables`, `domain_prefixes`, `blocked_tables`, `blocked_columns`) in `src/governance.py`.
- **Concept Used:** **Live Schema Introspection**, **5s Metadata TTL Caching (Cleared on Mutate)**, **Dynamic Table Auto-Discovery**, & **Least-Privilege Context Scoping**.

---

### Block 5 — The Translator (Guarded SQL Generator)
- **Simple Explanation:** Now the AI reads your English question and the safe table list from Block 4, and translates your English into a database question called **SQL**. If the primary AI (`Gemini 2.5 Flash`) is busy or rate-limited (`429`/`503`), a backup AI (`Groq`) automatically takes over. If you asked something completely unrelated to the database (like *"What is the weather in Tokyo?"*), the AI is instructed to return an empty query `""` instead of guessing.
- **How Your Query Moves & Transforms:**  
  `"Which hotels are available in Chennai and how many rooms?"` →  
  ```sql
  SELECT name, available_rooms FROM hotels WHERE city = 'Chennai'
  ```
- **Tool / Tech Stack Used:** `LangGraph` (`StateGraph`), `langchain-google-genai` (**Gemini 2.5 Flash**), `langchain-groq` (**Groq** circuit-breaker fallback), `Pydantic` structured output (`SQLGeneration`) in `src/db_graph.py` & `src/llm_router.py`.
- **Concept Used:** **Text-to-SQL with Structured Output**, **Multi-LLM Circuit Breaker Failover**, & **Out-of-Scope Abstention**.

---

### Block 6 — The Security Inspector (`sqlglot` AST Validator & Rewriter)
- **Simple Explanation:** Never blindly trust what an AI writes! Before the database runs the AI's SQL, a strict Python code inspector takes the SQL apart word-by-word (like checking every Lego brick in a model) and enforces hard rules:
  1. It MUST be a single `SELECT` (read-only). No `DROP`, `DELETE`, `UPDATE`, `UNION`, or `1=1` tricks.
  2. No `SELECT *` and no secret columns/tables.
  3. It **locks** the query to your company and city by wrapping any `WHERE` condition in parentheses and forcing `tenant_id = 'hotels_corp' AND city = 'Chennai'` onto **every** table (even across `JOIN`s), plus `LIMIT 50` so it can never dump millions of rows at once.
- **How Your Query Moves & Transforms:**  
  `SELECT name, available_rooms FROM hotels WHERE city = 'Chennai'` →  
  ```sql
  SELECT name, available_rooms FROM hotels
  WHERE (TRUE AND hotels.tenant_id = 'hotels_corp') AND hotels.city = 'Chennai'
  LIMIT 50
  ```
  *(If the AI made a syntax mistake, Block 6 sends the error back to Block 5 to fix it, up to 2 tries. If it tried to access a blocked table/column, it blocks immediately.)*
- **Tool / Tech Stack Used:** `sqlglot` (SQL Abstract Syntax Tree parser & rewriter) in `src/sql_guard.py`.
- **Concept Used:** **Zero-Trust AST Security**, **Deterministic Row-Level Isolation**, & **Self-Correction Loop (Cyclic Graph)**.

---

### Block 7 — The Safe Vault Reader (Read-Only Executor)
- **Simple Explanation:** The approved SQL goes to the database through a **read-only lock**—meaning even if something impossible slipped past Block 6, the database itself refuses to modify or delete anything. It also has a **5-second stopwatch** and uses **composite indexes** so it stays fast even with 20–30 lakh+ rows.
- **How Your Query Moves & Transforms:**  
  Safe SQL → executed on `SQLite (?mode=ro)` or `PostgreSQL (asyncpg READ ONLY)` → returns exact live rows:
  ```json
  [
    {"name": "Marina Bay Grand", "available_rooms": 18},
    {"name": "Coromandel Palace", "available_rooms": 12}
  ]
  ```
- **Tool / Tech Stack Used:** `sqlite3` (`?mode=ro` URI + WAL mode), `asyncpg` connection pool (`min_size=1, max_size=10`, `SET TRANSACTION READ ONLY` + `5000ms` timeout), composite indexes `(tenant_id, city)` in `src/db_graph.py` & `src/db_setup.py`.
- **Concept Used:** **Defense-in-Depth (Read-Only DB Transactions)**, **Connection Pooling**, **SQLite WAL Concurrency**, & **Indexed High-Scale Retrieval**.

---

### Block 8 — The Strict Reporter & Black-Box Recorder (Grounded Answer & Audit)
- **Simple Explanation:** Finally, the AI turns those exact database rows into a clean English sentence—with **zero guessing allowed**:
  - If the database returned **nothing** (or only `NULL`), we don't even call the AI; we reply: *"I checked the database, and no matching records were found in your authorized scope."*
  - If the question wasn't in the database, we reply: *"I checked the database, and that information is not available in your authorized scope."*
  - Otherwise, the AI writes a neat summary using **only** the numbers and names from Block 7.
  - Meanwhile, a "black-box flight recorder" saves the question, the rewritten SQL, whether it passed or was blocked, how many milliseconds it took, how many tokens were used, and the exact separated `Gemini Cost` and `Groq Cost`.
- **How Your Query Moves & Transforms:**  
  Live DB Rows → `"In Chennai, Marina Bay Grand has 18 available rooms and Coromandel Palace has 12 available rooms."`  
  + Saved to `db_agent_audit.db` and shown in the **Security Audit & Cost Log** tab.
- **Tool / Tech Stack Used:** `Gemini 2.5 Flash` / `Groq` (`grounded_answer` stage) + `SQLite` (`db_agent_audit.db`) in `src/db_graph.py` (`_node_finalize_answer`) & `src/audit_db.py`.
- **Concept Used:** **Strict DB-Only Grounding (Zero Hallucination)** & **Full Observability / Cost Telemetry**.

---

## 3. Complete Tech Stack Summary

| Layer | Tool / Library | Exact Role |
|---|---|---|
| **Brain / Workflow** | `LangGraph` (`StateGraph`) + `LangChain Core` | Connects Blocks 3–8 in a stateful graph with retries and gatekeeper routing |
| **AI Models & Failover** | `Gemini 2.5 Flash` + `Groq` (`src/llm_router.py`) | Translates English → SQL and DB Rows → English with automatic `429`/`503` failover |
| **SQL Security Guard** | `sqlglot` (`src/sql_guard.py`) | Parses SQL AST, blocks `UNION`/`1=1`/`SELECT *`/PII, injects `tenant_id` + `city` + `LIMIT 50` |
| **Data Validation** | `Pydantic v2` | Guarantees structured SQL output from the AI and validates API requests |
| **Web Server & Live Logs** | `FastAPI` + `Uvicorn` + `sse-starlette` (`app.py`) | Serves the UI and streams every step live to the browser via SSE |
| **Live Database** | `SQLite (?mode=ro)` & `PostgreSQL (asyncpg)` | Stores real-time multi-tenant data with composite indexes for 20–30L+ rows |
| **Audit & Cost Log** | `SQLite` (`db_agent_audit.db`, `src/audit_db.py`) | Records every allowed/blocked query, SQL, latency, tokens, and Gemini/Groq cost |
| **Frontend (Voice Paused)** | HTML/CSS/JS + Web Speech API + `edge-tts` (`static/index.html`) | 2-tab UI + Live DB Mutator (Voice UI paused via `VOICE_ENABLED = false`) |

---

## 4. Resource, Infrastructure & Operational Cost Optimizations

- **Singleton Agent & Persistent Circuit Breaker (`app.py`, `src/db_graph.py`):** Reuses one compiled LangGraph `StateGraph`, `MultiLLMRouter`, and HTTP client pool across all requests via FastAPI `lifespan` + `contextvars`, preserving `429`/`503` cooldown state across requests.
- **PostgreSQL Connection Pooling (`src/db_graph.py`):** Uses a shared `asyncpg` pool (`min_size=1, max_size=10`) instead of opening/closing TCP+TLS connections per query.
- **Schema & Query TTL Caching (`src/governance.py`, `src/db_graph.py`):** 5-second live metadata cache and 15-second identical-query cache (both invalidated immediately on `/api/demo/mutate`), saving 100% of LLM tokens on repeat queries.
- **Compact JSON Prompts (`src/db_graph.py`):** Uses `json.dumps(rows, separators=(",", ":"))` to cut `grounded_answer` input tokens by ~30%.
- **SQLite WAL Mode (`src/db_setup.py`, `src/audit_db.py`):** Enables `PRAGMA journal_mode=WAL` and `synchronous=NORMAL` so concurrent `?mode=ro` reads never block on audit or mutator writes.
- **Quota Protection (`app.py`):** Enforces `max_length=500` on `ChatRequest.question` and a sliding-window rate limit (`20 queries/minute` per IP) on `/api/chat/stream`.
