# Complete End-to-End Spoon-Feeding Guide: YourIT Real-Time Database Agent (OSHA Tracker)

> **The Big Idea in One Line:**  
> Imagine a super-strict school office with **3 locked filing cabinets** (**Standard User**, **Manager**, **HR Admin**). Instead of letting an AI read the whole cabinet by itself, our app checks **your ID card (API Key)**, hides secret names/phone numbers **before** talking to the AI, lets a **local offline AI (`qwen2.5-coder:3b`)** turn your English question into a **safe read-only SQL question**, inspects every Lego brick of that SQL, runs it on **Supabase PostgreSQL**, double-checks every word of the answer against real database rows, and writes a private receipt in an audit notebook.

---

## 1. Simple Step-by-Step Architecture (Plain Text Flow)

- **User Enters Question + API Key** (`http://127.0.0.1:8001/`)
  1. **Block 1 — Front Desk (`static/index.html`, `static/app.js`):** Sends your question + Bearer API key safely to the server and shows live steps.
  2. **Block 2 — Ticket Gate (`app.py`, `src/auth.py`):** Checks your `SHA-256` API key → locks your role (`osha_standard_user`, `osha_manager`, or `osha_hr_admin`), checks rate/token limits, and checks the 15-second LRU cache.
  3. **Block 3 — Bouncer & Secret-Word Masker (`intent_gatekeeper`, `src/pii_redactor.py`):** Blocks raw SQL, `DELETE`/`UPDATE`, and forbidden PII/PHI words *before* calling the AI; masks any accidental PII in your question.
  4. **Block 4 — Rulebook Librarian (`load_metadata`, `src/db_adapter.py`, `config/policies.json`):** Reads allowed tables, **column data types (`uuid`, `text`, `integer`)**, **foreign keys**, and **safe enum values** live from Supabase PostgreSQL (5-second cache, zero hardcoding).
  5. **Block 5 — Local AI SQL Translator (`generate_sql`, `src/llm_router.py`):** Sends the redacted question + live schema to **local Ollama (`qwen2.5-coder:3b`)** (`$0.00000` cloud cost; upgrades to **`Qwen/Qwen2.5-Coder-32B-Instruct` via vLLM** on GPU VM after the demo) to write **one `SELECT` query**.
  6. **Block 6 — Lego-Brick SQL Inspector (`validate_sql`, `src/sql_guard.py`):** Parses the SQL with `sqlglot` AST; blocks non-`SELECT`, 3-part names, and mismatched table-alias columns (e.g. `e.dept_name` on `establishments`), enforces role filters + `LIMIT 50`, and retries once with an exact hint if needed.
  7. **Block 7 — Live Database Execution & Output Masking (`execute_sql`, `src/db_adapter.py`, `src/pii_redactor.py`):** Runs the query in a strict `READ ONLY` Supabase transaction, retries once if a `WHERE` filter returns `0` rows/NULL, strips any blocked columns, masks HR SSNs (`***-**-XXXX`), and redacts free-text PII (`[REDACTED_NAME]`, `[REDACTED_PHONE]`).
  8. **Block 8 — Fast Answer / Fact-Checker & Audit Log (`finalize_answer`, `src/audit_db.py`):**
     - If the result is a **1-row count/sum**, formats it **instantly in code** (`Total chemicals: 6.`) with `0` extra AI tokens.
     - Otherwise, Qwen phrases a plain-English answer and `verify_and_ground_answer()` verifies every number and name against the real DB rows (zero hallucinations).
     - Saves the receipt and block-by-block timings in `database/db_agent_audit.db` (`telemetry_events` = single source of truth for both the **Security Audit & Cost Log** and **Inspect**).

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
| **RLS** | **Row-Level Security** | A lock *inside* PostgreSQL itself that hides rows unless your role matches the rule. |
| **AST** | **Abstract Syntax Tree** | Breaking a SQL sentence into labeled Lego bricks (`SELECT`, `FROM`, `WHERE`, `DELETE`) so Python can inspect every brick before running it. |
| **UUID** | **Universally Unique Identifier** | A long random ID code (like `11111111-1111-1111-1111-111111111111`) used to link tables together safely. |
| **SHA-256** | **Secure Hash Algorithm 256-bit** | A one-way digital fingerprint. You can turn an API key into a hash, but nobody can turn the hash back into the key. |
| **DLP** | **Data Loss Prevention** | Scanning text going *in* and coming *out* to catch and hide leaked names, phones, emails, or SSNs (`[REDACTED_NAME]`). |
| **LLM** | **Large Language Model** | The AI brain (**local `qwen2.5-coder:3b` via Ollama** for demo; **`Qwen2.5-Coder-32B-Instruct` via vLLM** for production VM). |
| **vLLM** | **Virtual Large Language Model (Engine)** | A fast production server that runs big open-source AI models on a company's own GPU VM so many users can query at once. |
| **RAG** | **Retrieval-Augmented Generation** | Copying documents into AI memory. We do **not** use RAG here because copied data goes stale; we query the **live** database instead. |
| **SSE** | **Server-Sent Events** | A live one-way walkie-talkie from the server to your browser so you see each security step happen in real time. |
| **LRU** | **Least Recently Used (Cache)** | A 500-slot memory shelf that remembers recent answers for 15 seconds so repeated questions cost `0` AI tokens. |
| **XSS** | **Cross-Site Scripting** | A hacker trick where someone types `<script>` into a text box (blocked here using `textContent` and `CSP`). |

---

## 3. How the Two Databases Work

1. **Database 1 — Supabase PostgreSQL (Live Business Data: 14 Base Tables + 3 Views):**
   - Hosted on Supabase (`aws-1-eu-west-1.pooler.supabase.com:5432`), connected in strict `READ ONLY` transactions as a non-superuser (`rolsuper = false`, `rolbypassrls = false`).
   - Full table-by-table breakdown & Mermaid diagram: see `docs/SUPABASE_DATABASE_COMPLETE_GUIDE.md`.
2. **Database 2 — Local Audit SQLite (`database/db_agent_audit.db`):**
   - Stores **only** receipts (`query_audits`, `telemetry_events`, `escalations`) — never business rows or raw user questions (`sha256:` hash by default).
   - Both the **Security Audit & Cost Log** table and the **Inspect** panel read directly from `telemetry_events` so duration, tokens, model (`local:qwen2.5-coder:3b`), and `$0.00000` cost always match 100%.

---

## 4. How the 3 Active API Keys & Role Controls Work

| Role Tier | Bearer API Key | What They Can Access | What Is Blocked / Redacted |
| :--- | :--- | :--- | :--- |
| **1. Standard User**<br/>(`osha_standard_user`) | `demo-osha-standard-key` | Operational tables (`establishments`, `osha_300a_summaries`, `osha_incidents`, `corrective_actions`, `chemical_inventory`, `site_inspections`, `safety_training_records`, public views) | `employees`, `privacy_case_registry`, `payroll`, `medical`, `witness_statements`, `budget_annual_usd`; free-text PII redacted (`[REDACTED_NAME]`, `[REDACTED_PHONE]`) |
| **2. Manager**<br/>(`osha_manager`) | `demo-osha-manager-key` | Everything Standard User sees **+** `departments` (`budget_annual_usd`) | All employee PII, payroll, medical records, `privacy_case_registry`, and write/delete SQL |
| **3. HR Admin**<br/>(`osha_hr_admin`) | `demo-osha-hr-admin-key` | Operational tables **+** `employees`, `v_employees_hr_masked`, `privacy_case_registry` | Raw SSNs always masked (`***-**-XXXX`); payroll, medical records, and write/delete SQL remain blocked |

---

## 5. Quick Q&A Cheat Sheet (If Naveen Asks...)

- **Q: "Did you hardcode the database tables inside the AI?"**  
  **A:** *"No. The agent has zero hardcoded table or column names. On every request, Block 4 reads `information_schema` (tables, column types, foreign keys, and safe enum values) live from Supabase, so any real-time database updates appear automatically."*
- **Q: "Which AI model is running right now, and how much does it cost?"**  
  **A:** *"Right now it is running 100% locally on my laptop using **Ollama (`qwen2.5-coder:3b`)** at **$0.00000** cloud cost. Because `3B` runs on laptop CPU, it takes ~15–40s per query and can occasionally slip on complex UUID joins; after the demo, we swap `.env` to **`Qwen/Qwen2.5-Coder-32B-Instruct` on vLLM (GPU VM)** for `<2s` latency and top-tier SQL accuracy with zero code changes."*
- **Q: "Can this run completely without internet?"**  
  **A:** *"The AI model (`Ollama`) already runs 100% offline. Internet is only used right now to reach Supabase Cloud; if you point `DATABASE_URL` to a local or company-intranet PostgreSQL/SQL Server, the entire system runs 100% air-gapped with zero internet."*
- **Q: "What if the AI hallucinates a number or tries to run `DELETE`?"**  
  **A:** *"Two independent locks stop writes: `sqlglot` AST blocks non-`SELECT` queries before reaching the DB, and Supabase only grants `SELECT`. For hallucinations, `verify_and_ground_answer()` checks every number and proper noun against the returned DB rows."*

---

## 6. How Real-Time Data Is Handled (Zero Stale Copies)

When someone adds, updates, or deletes a row (or adds a new table/column) in **Supabase PostgreSQL**, here is how our agent stays **real-time**:

1. **No Vector DB / No RAG Copies:** We never copy database rows into an AI memory store. Every query hits the **live Supabase PostgreSQL** database directly.
2. **Live Schema Refresh (`5s` TTL Cache):** Block 4 (`load_metadata`) checks `information_schema` directly from Supabase (`_SCHEMA_TTL_SECONDS = 5.0`). So any new table, column, or status value appears within **5 seconds** (or immediately if `invalidate_query_cache()` is called).
3. **Short Answer Cache (`15s` TTL, 500-Entry LRU):** Only identical repeated questions are cached for **15 seconds** (`_ANSWER_TTL_SECONDS = 15.0`) to protect the database from duplicate spam clicks. After 15 seconds, the next question re-queries live Supabase rows.
4. **Live Read-Only Execution (`execute_sql`):** Every non-cached query opens a fresh `READ ONLY` transaction on Supabase with a `5s` timeout (`statement_timeout`) and `LIMIT 50`, returning the exact current rows at that moment.

---

## 7. Site-Level + Role-Level Separation & How API Keys Are Made

### A. Orthogonal Site × Role Access Matrix (9 Keys)
We separate access cleanly on **two dimensions** (`Role` × `Site`) using `inherits` in `config/policies.json` (zero policy duplication):

| Site Scope | Standard User | Manager | HR Admin |
|---|---|---|---|
| **Austin Plant (`PLT-AUSTIN`)** | `demo-austin-standard-key` | `demo-austin-manager-key` | `demo-austin-hr-admin-key` |
| **Dallas Hub (`WH-DALLAS`)** | `demo-dallas-standard-key` | `demo-dallas-manager-key` | `demo-dallas-hr-admin-key` |
| **Company-Wide (Both Sites)** | `demo-osha-standard-key` | `demo-osha-manager-key` | `demo-osha-hr-admin-key` |

- **How Site Isolation Works:** For Austin/Dallas keys, `sql_guard.py` automatically injects `establishment_id = '<site-uuid>'` (or `id = '<site-uuid>'` on `establishments`, `site_code = 'PLT-AUSTIN'` / `'WH-DALLAS'` on views, and `IN (SELECT ...)` on child tables like `corrective_actions` and `privacy_case_registry`), while `restricted_keywords` blocks cross-site queries (`"dallas"` for Austin keys; `"austin"` for Dallas keys) and `PostgresAdapter` passes `app.establishment_id` for PostgreSQL RLS.

### B. How the API Keys Are Made & Verified (`src/auth.py`)
1. **Token Creation:** Demo keys use readable strings (`demo-austin-standard-key`); production keys use `secrets.token_urlsafe(32)` (256-bit random tokens).
2. **One-Way `SHA-256` Hashing:** Plain-text keys are **never** stored on the server. Each key is hashed with `hashlib.sha256` into a 64-char hex digest and mapped in `.env` (`API_KEYS_JSON`) to its exact Site + Role policy (`{"<sha256_hex>": "austin_standard_user"}`).
3. **Constant-Time Verification:** On every request (`Authorization: Bearer <key>`), `src/auth.py` hashes the incoming token with `SHA-256` and compares it using `hmac.compare_digest` (prevents timing attacks). Also supports **HS256 JWT** tokens and `database/api_keys.json` revocation.
