# YourIT Real-Time Multi-Tenant DB Agent — Architecture

## 1. End-to-End Architecture Flow

```mermaid
flowchart TD
    USER(["USER ENTERS QUESTION HERE<br/>Plain English Query + Bearer API Key (Port 8001)"]) --> B1

    subgraph S1 ["Step 1-2: Front Desk & Ticket Gate"]
        direction TB
        B1["Block 1: XSS-Safe Web UI (static/index.html + static/app.js)"]
        B2["Block 2: FastAPI Auth (SHA-256 Key / HS256 JWT), Rate & Token Budgets, 15s LRU Cache"]
        B1 --> B2
    end

    subgraph S2 ["Step 3-4: Bouncer & Rulebook Librarian"]
        direction TB
        B3["Block 3: Intent Gatekeeper & Question PII Redactor"]
        B4["Block 4: Live Supabase Schema, Column Types, FKs & Enum Introspector (5s TTL)"]
        CFG[("config/policies.json<br/>Role x Site Rulebooks (inherits)")] --> B4
        B3 -- "allowed & redacted" --> B4
    end

    subgraph S3 ["Step 5-6: Local AI SQL Translator & AST Inspector"]
        direction TB
        B5["Block 5: Local Qwen SQL Generator (Ollama qwen2.5-coder:3b -> GPU vLLM 32B)"]
        B6["Block 6: sqlglot AST Validator, Alias/Column Check, Function Blocker & Site/Role Scope Rewriter"]
        B5 --> B6
        B6 -- "retry with hint (max 2)" --> B5
    end

    subgraph S4 ["Step 7: Live Supabase PostgreSQL Execution"]
        direction TB
        B7["Block 7: PostgresAdapter (Read-Only + 5s Timeout + Source-Column SSN Masking & PII Redaction)"]
        DB[("Supabase PostgreSQL<br/>14 Base Tables + 3 Views via agent_ro + RLS")]
        B7 <-- "read-only SELECT (LIMIT 50)" --> DB
    end

    subgraph S5 ["Step 8: Fact-Checker & Unified Audit Log"]
        direction TB
        B8["Block 8: Fast 1-Row Scalar Formatter / Grounded Answer Verifier & Audit Logger"]
        ADB[("Audit & Telemetry Store<br/>query_audits + telemetry_events + escalations")]
        B8 -- "SHA-256 question, SQL, status, exact telemetry" --> ADB
    end

    B2 -- "cache miss" --> B3
    B4 -- "enriched schema ready" --> B5
    B6 -- "validated SQL" --> B7
    B7 -- "masked & redacted rows" --> B8

    B2 -- "cache hit (0 AI tokens)" --> B8
    B3 -- "blocked PII/PHI/cross-site" --> B8
    B4 -- "no authorized tables" --> B8
    B6 -- "blocked SQL / access denied" --> B8
    B7 -- "0-row / SQL retry" --> B5

    B8 --> OUT(["Verified Plain-English Answer + Enforced Safe SQL"])

    style USER fill:#1d4ed8,stroke:#93c5fd,color:#ffffff,stroke-width:2px
    style OUT fill:#065f46,stroke:#6ee7b7,color:#ffffff,stroke-width:2px
```

---

## 2. Core Components

| Layer | Module(s) | Responsibility |
| :--- | :--- | :--- |
| **Auth & Budgets** | `app.py`, `src/auth.py` | SHA-256 API keys (`hmac.compare_digest`), HS256 JWTs, per-IP/tenant rate limits, daily token budgets, 15s LRU answer cache |
| **Gatekeeper & DLP** | `src/db_graph.py`, `src/pii_redactor.py` | Blocks raw SQL, write ops, cross-site terms, and forbidden PII/PHI pre-LLM; redacts question PII; masks SSNs (`***-**-XXXX`) & free-text PII by **source column** |
| **Policy & Inheritance** | `src/governance.py`, `config/policies.json` | Orthogonal **Role × Site** policies (`osha_standard_user`, `osha_manager`, `osha_hr_admin` + `austin_*`, `dallas_*` via `inherits`) |
| **Live Supabase DB** | `src/db_adapter.py`, `supabase_rls_hardening.sql` | Direct `asyncpg` pool (`READ ONLY` transactions, `statement_timeout`, `app.tenant_id`, `app.establishment_id`, `SET LOCAL ROLE`), dynamic `information_schema` introspection (`5s` TTL) |
| **AST SQL Guardrail** | `src/sql_guard.py` | `sqlglot` (`postgres` dialect) blocks non-`SELECT`, `SELECT *`, 3-part names, functions on sensitive columns, and invalid table aliases; injects `establishment_id`, `site_code`, child-table `IN (SELECT ...)` filters, and `LIMIT 50` |
| **Local LLM Router** | `src/llm_router.py` | Routes to local **Ollama (`qwen2.5-coder:3b`)** (`$0.00000` cost, `120s` timeout) or production **vLLM (`Qwen2.5-Coder-32B-Instruct`)** |
| **Audit & Telemetry** | `src/audit_db.py` | `telemetry_events` is the single source of truth for both the **Security Audit & Cost Log** and **Inspect** |
