# YourIT LinkedIn Lead-Gen Agent — Numbered Block Architecture & Sales Guide

## 1. End-to-End Numbered Block Architecture

```mermaid
flowchart TD
    B1["Block 1: Sales Team Web UI / CLI\nPrompt: e.g. '20 CEOs in casino in USA'"] --> B2["Block 2: FastAPI + SSE Server\n(/api/run/stream)"]
    B2 --> B3["Block 3: Prompt Parser & Sheet Dedupe Reader\nPydantic extracts count, role, industry, location\n+ Reads existing Sheet URLs"]

    B3 --> B4["Block 4: Agent 1 - Profile Discovery\nParallel Search Fan-Out:\nSerper | Exa | Tavily | SerpApi | DDGS"]
    B4 --> B5["Block 5: HR-Copilot Grader & Exact-Count Loop\nValid /in/ profile + Decision Maker + Industry/Location Fit"]

    B5 -- "approved < count\n(rotate city/hub queries)" --> B4
    B5 -- "approved == count" --> B6["Block 6: Agent 2 - Parallel Company Research\n6 Workers: Website + Company LinkedIn + Contact\nTier 1 httpx -> Tier 2 Scrapling -> Tier 2.5 Jina -> LLM"]

    B6 --> B7["Block 7: Real-Time UI Stream, Sheets A:T & Audit\n1) Live row-by-row UI table + log ticks\n2) Batch write Tracker!A:T (gspread + tenacity)\n3) Per-query CSV + SQLite Audit DB"]
```

---

## 2. Block-by-Block Explanation

* **Block 1 — Sales Team Web UI / CLI (`static/index.html`, `run_cli.py`):**
  Sales rep enters a dynamic prompt (`Count`, `Designation`, `Industry`, `Location`), e.g. `"20 CEOs in casino in USA"` or `"30 CTOs in fintech in Europe"`.
* **Block 2 — FastAPI + SSE Server (`app.py`):**
  Accepts `POST /api/run/stream` and streams live progress events to the browser.
* **Block 3 — Prompt Parser & Sheet Dedupe Reader (`parse_prompt`):**
  Extracts `{count, designation, industry, location}` via Pydantic, sets `CandidateType = "Decision Maker"`, and reads existing `MemberLinkedInURL` rows from `SDR Command Centre` to prevent duplicates.
* **Block 4 — Agent 1: Ban-Free Profile Discovery (`discover_profiles`):**
  Queries `site:linkedin.com/in/` across **5 search providers in parallel** (`Serper`, `Exa`, `Tavily`, `SerpApi`, `DDGS`) — zero LinkedIn logins or bot scraping.
* **Block 5 — HR-Copilot Grader & Exact-Count Loop (`grade_and_dedupe`):**
  Validates `/in/` URLs, decision-maker seniority, industry/location fit, and extracts the **actual** LinkedIn designation. Loops back to Block 4 with hub-diversified queries until `approved == requested_count`.
* **Block 6 — Agent 2: Parallel Company Research (`research_companies`):**
  Runs 6 parallel workers to extract Company Website, Company LinkedIn, Careers, Contact Us, emails, employee count, and a 3–5 sentence **company-only** summary (Column T) via `httpx → Scrapling → Jina Reader` + `Gemini → Groq`.
* **Block 7 — Real-Time UI Stream, Sheets A:T & Audit (`write_and_audit`):**
  Streams rows live to the UI table, batch-writes `Tracker!A{start}:T{end}` (preserving Columns `U+`), saves a per-query CSV, and logs the run in SQLite.

---

## 3. How the Sales Team Uses It

1. Open the Web UI (**http://127.0.0.1:8000** locally, or your Render URL).
2. Confirm **`Gemini: ON`**, **`Groq: ON`**, **`Google Sheet: ON`**.
3. Type any dynamic prompt (`"20 CEOs in casino in USA"`, `"30 CTOs in fintech in Europe"`).
4. Click **Run Agent** — rows appear live in the table and automatically sync into **`SDR Command Centre` (`Tracker!A:T`)**.

---

## 4. Tools, APIs, Free Limits & Lifetime Strategy

| Tool | Free Quota | Renewal / Limit |
|---|---|---|
| **Exa** | **\$10 / month** (~2,500 Lite searches) | **Resets monthly** (10 QPS, no card) |
| **Tavily** | **1,000 credits / month** | **Resets monthly** (100 RPM, no card) |
| **SerpApi** | **250 searches / month** | **Resets monthly** (250/hr, no card) |
| **Serper** | **2,500 queries** | One-time bonus (~50 QPS) |
| **DDGS / Jina / httpx / Scrapling** | **Unlimited / 20 RPM** | Always free keyless |
| **Gemini 2.5 Flash → Groq** | **Free tier** | Resets per minute / day |
| **Render (`render.com`)** | **750 hours / month** | Free Docker hosting, **no card** |

**Lifetime Strategy (\$0/mo):** Monthly-resetting search pool (**3,750+ searches/mo**) + **Service Account** (`service_account.json`, never expires) + **Render Free Tier** (750 hrs/mo).

---

## 5. Abbreviations & Full Forms

* **API:** Application Programming Interface | **LLM:** Large Language Model | **SERP:** Search Engine Results Page
* **SSE:** Server-Sent Events | **UI / CLI:** User Interface / Command-Line Interface | **URL:** Uniform Resource Locator
* **CSV:** Comma-Separated Values | **JSON:** JavaScript Object Notation | **DB:** Database
* **SDR:** Sales Development Representative | **POC:** Proof of Concept | **TLS:** Transport Layer Security
* **RPM / TPM / RPD / QPS:** Requests Per Minute / Tokens Per Minute / Requests Per Day / Queries Per Second | **OAuth:** Open Authorization

---

## 6. Tech Stack & Agentic AI Concepts (Where & How Used)

* **Tech Stack:** `LangGraph` + `FastAPI` + `sse-starlette` + `Pydantic v2` + `Gemini 2.5 Flash` + `Groq` + `Serper/Exa/Tavily/SerpApi/DDGS` + `httpx/Scrapling/Jina/ScrapeGraphAI` + `gspread` + `tenacity` + `SQLite` + `Docker/Render`.
* **Cyclic StateGraph (`lead_graph.py`):** Loops Agent 1 → Grader until `approved == count`.
* **2-Stage Multi-Agent Specialization:** Agent 1 discovers/grades people; Agent 2 researches companies in parallel (`6` workers).
* **LLM-as-a-Grader (`_node_grade_and_dedupe`):** Filters `/in/` profiles, decision-maker seniority, industry/location fit, and dedupes against the Sheet.
* **Multi-LLM Router (`llm_router.py`):** `Gemini 2.5 Flash → Groq (120B → 20B → Qwen 27B)` fallback with Pydantic structured output.
* **Parallel Tool Fan-Out & Tiered Scraping (`multi_scraper.py`):** Concurrent search + `httpx → Scrapling → Jina → ScrapeGraphAI` fallback.
* **Grounded Generation & Audit (`audit_db.py`, `sheets_client.py`):** Company-only summaries from scraped text + SQLite/CSV/Sheet audit.
