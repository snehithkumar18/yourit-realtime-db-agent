# Complete End-to-End Spoon-Feeding Guide: YourIT Real-Time Database Agent (OSHA Tracker)

> **The Big Idea in One Line:**  
> Imagine a super-strict company office with **two plants** (**Austin Plant** & **Dallas Hub**) and **three job levels** (**Standard User**, **Manager**, **HR Admin**). Instead of letting an AI read the whole database by itself, our app checks **your ID card (API Key)**, locks you to your **plant and role**, hides secret names/phone numbers **before** talking to the AI, lets a **local offline AI (`qwen2.5-coder:3b`)** turn your English question into a **safe read-only PostgreSQL query**, inspects every Lego brick of that SQL, runs it on **Supabase PostgreSQL**, double-checks every word of the answer against real database rows, and writes a private receipt in the Audit & Telemetry Log.

---

## 1. Simple Step-by-Step Architecture (Plain Text Flow)

- **User Enters Question + API Key** (`http://127.0.0.1:8001/`)
  1. **Block 1 — Front Desk (`static/index.html`, `static/app.js`):** Sends your question + Bearer API key safely to the server and streams live execution steps.
  2. **Block 2 — Ticket Gate (`app.py`, `src/auth.py`):** Hashes your Bearer key with `SHA-256` (`hmac.compare_digest`) → locks your **Site + Role** (`austin_standard_user`, `dallas_manager`, `osha_hr_admin`, etc.), checks rate/token limits, and checks the 15-second LRU cache.
  3. **Block 3 — Bouncer & Secret-Word Masker (`intent_gatekeeper`, `src/pii_redactor.py`):** Blocks raw SQL, `DELETE`/`UPDATE`, cross-site keywords (`"dallas"` for Austin keys; `"austin"` for Dallas keys), and forbidden PII/PHI words *before* calling the AI; masks accidental PII in your question.
  4. **Block 4 — Rulebook Librarian (`load_metadata`, `src/db_adapter.py`, `config/policies.json`):** Reads allowed tables, **column data types (`uuid`, `text`, `integer`)**, **foreign keys**, and **safe enum values** live from **Supabase PostgreSQL** (`information_schema`, 5-second cache, zero hardcoding).
  5. **Block 5 — Local AI SQL Translator (`generate_sql`, `src/llm_router.py`):** Sends the redacted question + live schema to **local Ollama (`qwen2.5-coder:3b`)** (`$0.00000` cloud cost; upgrades to **`Qwen/Qwen2.5-Coder-32B-Instruct` via vLLM** on GPU VM after the demo) to write **one `SELECT` query**.
  6. **Block 6 — Lego-Brick SQL Inspector (`validate_sql`, `src/sql_guard.py`):** Parses the SQL with `sqlglot` AST (`postgres` dialect); blocks non-`SELECT`, `SELECT *`, 3-part names, SQL functions (`substr`, `lower`) on sensitive columns, and mismatched table-alias columns; injects mandatory **Site filters** (`establishment_id`, `site_code`, and child-table `IN (SELECT ...)` subqueries) + `LIMIT 50`; retries once with an exact hint if needed.
  7. **Block 7 — Live Supabase Execution & Output Masking (`execute_sql`, `src/db_adapter.py`, `src/pii_redactor.py`):** Runs the query in a strict `READ ONLY` **Supabase PostgreSQL** transaction (`SET LOCAL statement_timeout`, `app.tenant_id`, `app.establishment_id`), retries once if a `WHERE` filter returns `0` rows/NULL, strips any blocked columns, and masks SSNs (`***-**-XXXX`) + redacts free-text PII (`[REDACTED_NAME]`, `[REDACTED_PHONE]`) by **source column** (even across aliases, subqueries, and joins).
  8. **Block 8 — Fast Answer / Fact-Checker & Audit Log (`finalize_answer`, `src/audit_db.py`):**
     - If the result is a **1-row count/sum**, formats it **instantly in code** (`Total days away cases: 1.`) with `0` extra AI tokens.
     - Otherwise, Qwen phrases a plain-English answer and `verify_and_ground_answer()` verifies every number and name against the real DB rows (zero hallucinations).
     - Saves the receipt (`sha256:` question hash, enforced SQL, status) and block-by-block timings in the **Audit & Telemetry Store** (`telemetry_events` = single source of truth for both the **Security Audit & Cost Log** and **Inspect**).

---

## 2. Full Forms & Terms (If Anyone Asks "What Does That Word Mean?")

| Short Term | Full Form | 5th-Grade Explanation |
| :--- | :--- | :--- |
| **SQL** | **Structured Query Language** | The special language used to ask questions to a database (like `SELECT COUNT(*) FROM osha_incidents`). |
| **API** | **Application Programming Interface** | A messenger that carries your request from the webpage to the Python server and brings the answer back. |
| **PII** | **Personally Identifiable Information** | Details that identify a real person: full name, phone number, home address, email, SSN. |
| **PHI** | **Protected Health Information** | Private medical details about a person: blood type, allergies, drug tests, medications, doctor notes, HIV/PEP records. |
| **OSHA** | **Occupational Safety and Health Administration** | The US workplace safety agency that tracks worker injuries (Form 300/300A) and privacy cases. |
| **CAPA** | **Corrective and Preventive Action** | A safety fix-it task created after an accident so it doesn't happen again. |
| **RBAC** | **Role-Based Access Control** | Giving different people different keys (**Standard User** vs **Manager** vs **HR Admin**) so each person only sees what their job allows. |
| **RLS** | **Row-Level Security** | A lock *inside* Supabase PostgreSQL itself that hides rows unless your role and site match the rule. |
| **AST** | **Abstract Syntax Tree** | Breaking a SQL sentence into labeled Lego bricks (`SELECT`, `FROM`, `WHERE`, `DELETE`) so Python can inspect every brick before running it. |
| **UUID** | **Universally Unique Identifier** | A long random ID code (like `11111111-1111-1111-1111-111111111111`) used to link tables together safely. |
| **SHA-256** | **Secure Hash Algorithm 256-bit** | A one-way digital fingerprint. You can turn an API key into a hash, but nobody can turn the hash back into the key. |
| **DLP** | **Data Loss Prevention** | Scanning text going *in* and coming *out* to catch and hide leaked names, phones, emails, or SSNs (`[REDACTED_NAME]`). |
| **LLM** | **Large Language Model** | The AI brain (**local `qwen2.5-coder:3b` via Ollama** for demo; **`Qwen2.5-Coder-32B-Instruct` via vLLM** for production VM). |
| **vLLM** | **Virtual Large Language Model (Engine)** | A fast production server that runs big open-source AI models on a company's own GPU VM so many users can query at once. |
| **RAG** | **Retrieval-Augmented Generation** | Copying documents into AI memory. We do **not** use RAG here because copied data goes stale; we query **live Supabase PostgreSQL** instead. |
| **SSE** | **Server-Sent Events** | A live one-way walkie-talkie from the server to your browser so you see each security step happen in real time. |
| **LRU** | **Least Recently Used (Cache)** | A 500-slot memory shelf that remembers recent answers for 15 seconds so repeated questions cost `0` AI tokens. |
| **XSS** | **Cross-Site Scripting** | A hacker trick where someone types `<script>` into a text box (blocked here using `textContent` and `CSP`). |

---

## 3. Live Database Architecture (Supabase PostgreSQL)

- **Database Engine:** **PostgreSQL** hosted on **Supabase** (`aws-1-eu-west-1.pooler.supabase.com:5432`), connected via **Direct (`asyncpg`)** in strict `READ ONLY` transactions as a non-superuser (`rolsuper = false`, `rolbypassrls = false`) with **RLS** enabled on all 14 base tables and `0` grants to `anon`/`authenticated`.
- **Tables & Views:** **14 Base Tables + 3 Views** (`establishments`, `departments`, `osha_300a_summaries`, `osha_incidents`, `corrective_actions`, `chemical_inventory`, `site_inspections`, `safety_training_records`, `employees`, `privacy_case_registry`, `employee_compensation_payroll`, `employee_medical_records`, `witness_statements`, `guardrail_audit_logs`, plus `v_osha_300_public`, `v_corrective_actions_public`, `v_employees_hr_masked`). See `docs/SUPABASE_DATABASE_COMPLETE_GUIDE.md` for full table diagrams.

---

## 4. Orthogonal Site × Role Access Matrix (9 API Keys)

We separate access cleanly on **two dimensions** (`Role` × `Site`) using `inherits` in `config/policies.json`:

| Site Scope | Standard User | Manager | HR Admin |
|---|---|---|---|
| **Austin Plant (`PLT-AUSTIN`)** | `demo-austin-standard-key` | `demo-austin-manager-key` | `demo-austin-hr-admin-key` |
| **Dallas Hub (`WH-DALLAS`)** | `demo-dallas-standard-key` | `demo-dallas-manager-key` | `demo-dallas-hr-admin-key` |
| **Company-Wide (Both Sites)** | `demo-osha-standard-key` | `demo-osha-manager-key` | `demo-osha-hr-admin-key` |

- **Standard User:** Operational safety tables only (`establishments`, `osha_300a_summaries`, `osha_incidents`, `corrective_actions`, `chemical_inventory`, `site_inspections`, `safety_training_records`). Free-text PII is redacted (`[REDACTED_NAME]`, `[REDACTED_PHONE]`). Blocks `employees`, `privacy_case_registry`, `budget`, payroll, medical, and witness tables.
- **Manager:** Standard User access **+** `departments.budget_annual_usd`. Zero employee PII.
- **HR Admin:** Operational tables **+** `employees` (SSNs masked as `***-**-XXXX`) **+** `privacy_case_registry`. Payroll, medical records, and witness statements are strictly blocked.

---

## 5. How Real-Time Data & API Keys Work

- **Real-Time Data (Zero Stale Copies):** Block 4 (`load_metadata`) reads `information_schema` live from Supabase (`5s` cache TTL), and identical answers are cached for at most `15s` (500-entry LRU). Any new row, updated budget/status, or schema change in Supabase is picked up automatically without restarting the agent.
- **How API Keys Are Made (`src/auth.py`):** Demo keys use readable strings (`demo-austin-standard-key`); production keys use `secrets.token_urlsafe(32)` (or **HS256 JWT** tokens). Plain-text keys are **never** stored on the server — only their **one-way `SHA-256` hash** (`API_KEYS_JSON` in `.env`), verified with constant-time `hmac.compare_digest`.

---

## 6. Quick Q&A Cheat Sheet (If Naveen Asks...)

- **Q: "Did you hardcode the database tables inside the AI?"**  
  **A:** *"No. The agent has zero hardcoded table or column names. On every request, Block 4 reads `information_schema` (tables, column types, foreign keys, and safe enum values) live from Supabase, so any real-time database updates appear automatically."*
- **Q: "Why did you choose Direct Connection string in Supabase instead of ORM, Framework, or MCP?"**  
  **A:** *"Direct (`asyncpg`) lets us read `information_schema` dynamically without hardcoding ORM models, enforce `READ ONLY` transactions, `SET LOCAL ROLE`, `statement_timeout`, and PostgreSQL RLS — and it's 100% portable to any on-prem PostgreSQL by changing one `DATABASE_URL` line."*
- **Q: "Which AI model is running right now, and what changes in production?"**  
  **A:** *"For the laptop demo, it runs 100% locally on **Ollama (`qwen2.5-coder:3b`)** at **$0.00000** cloud cost. For production on the GPU VM, we swap `.env` to **`Qwen/Qwen2.5-Coder-32B-Instruct` via vLLM** for `<2s` latency and top-tier SQL accuracy, and run `supabase_rls_hardening.sql` with `PG_ENFORCE_DB_ROLE=true`."*
- **Q: "Can this run completely without internet?"**  
  **A:** *"The AI model (`Ollama`) already runs 100% offline. Internet is only used right now to reach Supabase Cloud; if you point `DATABASE_URL` to an on-prem PostgreSQL inside your company network, the entire system runs 100% air-gapped with zero internet."*
