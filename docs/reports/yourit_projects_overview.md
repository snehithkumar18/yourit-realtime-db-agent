# YourIT — Complete Status, Architecture & Tech Stack Guide

## 1. Why Both Servers Are Running Right Now

| Port | Folder | Project | Status |
|---|---|---|---|
| **http://127.0.0.1:8000** | `sales-outreach-automation-langgraph` | **Project 1:** LinkedIn Lead-Gen & Company Research Agent | **Built, Tested, Delivered & Upgraded** (pushed to private GitHub `linkedin-automation`) |
| **http://127.0.0.1:8001** | `yourit-realtime-db-agent` | **Project 2:** Real-Time Multi-Tenant Database Agent | **Phase 1 Built & Verified** (Chat + Voice + AST Guardrails + Live Mutator) |

*(They run on two separate ports so you can demo or test either project anytime without port conflicts.)*

---

## 2. Project 1 — LinkedIn Lead-Gen Agent (`:8000`)

### What Is Done
* **2-Stage Cyclic LangGraph Pipeline:** Dynamic prompt parser (with typo normalization like `EDUTECH → EdTech`) → Agent 1 Load-Balanced Query Sharding → HR-Copilot Grader & Exact-Count Loop → Agent 2 Parallel Company Research (`6` workers) → Manual Review & Sheet Submit.
* **Strict 3-Layer Website Validation Gate:** Blocks Forbes, Medium, Quora, news/article paths, and directories; scores brand-to-domain match; opens every company site (`httpx → Scrapling → Jina Reader`) and tags each row `VERIFIED` or `REVIEW`.
* **Human-in-the-Loop Submit:** Checkboxes + **Submit Approved Leads to Google Sheet** (`Tracker!A:T`, dedupes existing rows, preserves Columns `U+`).
* **Enterprise Telemetry (`Agent` & `History & Telemetry` tabs):** Logs per-block latency (ms), tokens, LLM speed (`tok/s`), and separated `Gemini Cost` / `Groq Cost` in SQLite.
* **GitHub & Deploy Ready:** Pushed to `snehithkumar18/linkedin-automation` (`main`) with `Dockerfile`, `Procfile`, `render.yaml`, and `docs/YOURIT_ARCHITECTURE_AND_USER_GUIDE.md`.

### Architecture
```mermaid
flowchart TD
    B1["Block 1: Sales UI (:8000) / CLI"] --> B2["Block 2: FastAPI + SSE"]
    B2 --> B3["Block 3: Prompt Parser + Sheet Dedupe"]
    B3 --> B4["Block 4: Agent 1 Sharded Search\nSerper | Exa | Tavily | SerpApi | DDGS"]
    B4 --> B5["Block 5: HR-Copilot Grader\n(Loops until approved == count)"]
    B5 -- "more" --> B4
    B5 -- "ready" --> B6["Block 6: Agent 2 Company Research\nhttpx -> Scrapling -> Jina + LLM"]
    B6 --> B7["Block 7: Review Table -> Manual Submit to Tracker!A:T\n+ SQLite Telemetry & History Tab"]
```

### Tech Stack
`LangGraph` · `FastAPI` + `sse-starlette` · `Pydantic v2` · `Gemini 2.5 Flash` → `Groq` · `Serper` / `Exa` / `Tavily` / `SerpApi` / `DDGS` · `httpx` / `BeautifulSoup4` / `Scrapling` / `Jina Reader` / `ScrapeGraphAI` · `gspread` + `tenacity` · `SQLite` · `Docker` / `Render`

---

## 3. Project 2 — Real-Time Multi-Tenant DB Agent (`:8001`)

### What Is Done
* **Multi-Tenant Enterprise DB (`database/enterprise.db`):** Seeded with composite indexes (for 20–30L+ row scale) across 3 isolated tenants: `Chennai Hotels`, `Hospital Alpha`, and `Hospital Beta`.
* **7-Layer Zero-Trust Guardrails (`sqlglot` AST + Python Rewriter):**
  1. Pre-SQL Intent & PII/PHI Gatekeeper (blocks phone, parent name, Aadhaar/SSN, diagnosis, treatment, cross-tenant/cross-city requests).
  2. `SELECT`-only AST gate (blocks `DROP`, `DELETE`, `UPDATE`, `INSERT`, `;`, `--`).
  3. Sensitive table/column blocklist + `SELECT *` blocker.
  4. Deterministic `WHERE tenant_id = '...'` (and `city = 'Chennai'`) AST injection.
  5. Mandatory `LIMIT 50` + `5s` timeout.
  6. Live schema introspection (`get_live_scoped_schema`) with graceful schema-drift handling (added/dropped tables).
  7. Grounded answer generation + full SQLite audit (`db_agent_audit.db`) with separated `Gemini Cost` / `Groq Cost`.
* **UI & Live Proof Tools:** Chat + Web Speech API Voice input/output, Tenant Switcher, Live DB Mutator (`Toggle Marina Rooms`, `Add Chennai Hotel`, `Drop/Restore hotel_revenue`), and `Security Audit & Cost Log` tab.
* **All Enterprise Tests Passed:** Verified AST guardrails, Chennai scope, cross-city block, PII/PHI block, tenant isolation, and schema-drift mutation.

### Architecture
```mermaid
flowchart TD
    U["Block 1: Chat + Voice UI (:8001)\nTenant Switcher + Live DB Mutator"] --> F["Block 2: FastAPI + SSE"]
    F --> G1["Block 3: Intent & PII Gatekeeper\nBlocks PII/PHI & Cross-Tenant"]
    G1 --> M["Block 4: Live Metadata & Scope Engine\nReads live DB schema (handles dropped tables)"]
    M --> S["Block 5: Guarded SQL Generator\nGemini 2.5 Flash -> Groq"]
    S --> V["Block 6: sqlglot AST Validator & Rewriter\nSELECT-only | Injects tenant_id + city + LIMIT 50"]
    V --> E["Block 7: Read-Only Executor (?mode=ro, 5s timeout)"]
    E -- "schema error (1 retry)" --> S
    E --> A["Block 8: Grounded Answer + TTS + Security Audit Log"]
```

### Tech Stack
`LangGraph` · `FastAPI` + `sse-starlette` · `sqlglot` (AST SQL Guard) · `Pydantic v2` · `Gemini 2.5 Flash` → `Groq` · `SQLite` (`?mode=ro`, PostgreSQL/Supabase-ready) · `Web Speech API` (Voice)

### What's Left for Project 2 (Tomorrow)
* Optional PostgreSQL/Supabase connection string testing (`DATABASE_URL`), load/20–30L row benchmark demo, and pushing Project 2 to its own private GitHub repo + docs before tomorrow's handoff.
