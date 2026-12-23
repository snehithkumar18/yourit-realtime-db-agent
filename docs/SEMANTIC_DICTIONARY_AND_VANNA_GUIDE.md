# Semantic Database Dictionary, Vanna.ai Architecture & Demo Spoon-Feeding Guide

## 1. Yes — We Created `config/schema_dictionary.json` (JSON Metadata Layer)

**Important Clarification:**
- **Real data stays in Supabase PostgreSQL** (never copied into JSON).
- **SQL queries are still used** to fetch live real-time rows from Supabase.
- What lives in [schema_dictionary.json](file:///c:/Users/NEHITH/Documents/YOURIT/yourit-realtime-db-agent/config/schema_dictionary.json) is **ONLY the metadata dictionary** that teaches Qwen *what* each table and column means:
  - `means`: Plain-English business description of every table and column.
  - `type`: Column data type (`uuid`, `text`, `integer`, `numeric`, `date`, `boolean`).
  - `also_called`: Business synonyms/aliases (e.g., `days_away_from_work` → `["lost days", "dafw", "days away"]`; `budget_annual_usd` → `["budget", "cost", "spend"]`).
  - `joins`: Foreign-key relationships (`establishment_id -> establishments.id`).
  - `samples`: **2–3 fake/masked sample rows only** — **zero real names, SSNs, or medical data**.

---

## 2. How Schema Changes (Renames, Adds, Deletes) & Security Work

In [schema_dictionary.py](file:///c:/Users/NEHITH/Documents/YOURIT/yourit-realtime-db-agent/src/schema_dictionary.py), `sync_dictionary_with_live_schema()` runs against live Supabase `information_schema`:
1. **New Table or New Column Added:** Detected automatically and added to `schema_dictionary.json` with **`"approved": false`** (security gate: hidden from Qwen until an admin reviews and approves it, and logged as `schema_drift`).
2. **Column Renamed (e.g., `cost` → `invoice`):** Keeping `cost` in `also_called` lets Top-K retrieval still match *"total cost"* to `invoice`.
3. **Column Deleted:** Marked `"removed": true` while preserving historical alias metadata.

---

## 3. How Vanna.ai (`venna.ai` in transcript) Works & How We Used Its Pattern

**What Vanna.ai does:**
1. Instead of dumping 50–100+ tables into an LLM prompt, Vanna indexes **DDL/Schema Metadata + Business Documentation + Verified Question→SQL pairs**.
2. At query time, Vanna **retrieves only the Top-K relevant tables and reference SQL patterns** for that specific question and passes that small, focused context to the LLM.

**How we wired it into Project 2 (`retrieve_relevant_context` in `src/schema_dictionary.py`):**
- Scores every authorized table against the user's question (matching table names, descriptions, column names, and `also_called` synonyms like `"lost days"` → `days_away_from_work`).
- Sends **only the Top 4 relevant tables** + their joins + 1 fake sample row + up to 2 matching SQL pattern examples to `qwen2.5-coder:3b`.
- **Result:** Prompt size shrinks dramatically, works even when the database grows to 100+ tables, and avoids hallucinations.

---

## 4. Speed Optimizations Implemented

1. **Top-K Schema Retrieval:** Sends only relevant tables instead of all 13–16 tables.
2. **Keep Ollama Warm (`keep_alive: "30m"`, `max_tokens: 220`):** Keeps `qwen2.5-coder:3b` loaded in RAM (`src/llm_router.py`).
3. **Single-LLM-Call Deterministic Formatting (`src/db_graph.py`):** Both 1-row scalar counts/sums AND clean multi-row tables/lists (≤ 20 rows without narrative text) format deterministically in `0.1ms` with **0 extra LLM tokens** — cutting out the second 15–20s LLM call.
4. **Honest Laptop CPU Reality:** On your laptop's CPU (`15.4 GiB` RAM, no GPU), `qwen2.5-coder:3b` still takes **~20–35s per LLM SQL call** (instant `<0.05s` for guardrail blocks and `15s` cache hits). Reaching **2–3 seconds** for every LLM query requires running `Qwen2.5-Coder-32B-Instruct` on the **GPU VM (vLLM)** after the demo.
