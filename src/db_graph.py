"""6-Node Cyclic LangGraph Real-Time Database Agent with Zero-Trust Guardrails."""

from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import re
import time
import uuid
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from typing import Any, Optional, TypedDict

from langgraph.graph import END, StateGraph
from pydantic import BaseModel, Field

from src.audit_db import DBAuditLog
from src.config import settings
from src.db_adapter import DatabaseAdapter, create_adapter
from src.governance import (
    SENSITIVE_TERMS_GLOBAL,
    TenantPolicy,
    get_effective_blocked_columns,
    get_policy,
)
from src.llm_router import MultiLLMRouter
from src.pii_redactor import PIIRedactor, verify_and_ground_answer
from src.schema_dictionary import retrieve_relevant_context, sync_dictionary_with_live_schema
from src.sql_guard import extract_result_source_columns, validate_and_rewrite_sql

logger = logging.getLogger(__name__)
ProgressHook = Optional[Callable[[dict[str, Any]], Awaitable[None]]]

_cv_query_id: contextvars.ContextVar[str] = contextvars.ContextVar("db_query_id", default="")
_cv_progress: contextvars.ContextVar[ProgressHook] = contextvars.ContextVar("db_progress", default=None)

_ANSWER_CACHE: OrderedDict[tuple[str, str], tuple[float, dict[str, Any]]] = OrderedDict()
_ANSWER_CACHE_MAX = 500
_ANSWER_TTL_SECONDS = 15.0

_SCHEMA_CACHE: dict[tuple[str, str], tuple[float, dict[str, list[str]]]] = {}
_SCHEMA_CTX_CACHE: dict[tuple[str, str], tuple[float, str]] = {}
_SCHEMA_TTL_SECONDS = 5.0


def invalidate_query_cache() -> None:
    """Clear cached query answers and adapter schema cache (called after DB/schema mutations)."""
    _ANSWER_CACHE.clear()
    _SCHEMA_CACHE.clear()
    _SCHEMA_CTX_CACHE.clear()


class IntentDecision(BaseModel):
    is_allowed: bool = Field(
        description="False if asking for sensitive PII/PHI, other tenants/cities outside scope, or write/drop SQL"
    )
    refusal_reason: str = Field(
        default="",
        description="Polite refusal if is_allowed is False",
    )


class SQLGeneration(BaseModel):
    sql: str = Field(description="Single read-only SELECT SQL query using ONLY allowed tables/columns")


class DBState(TypedDict):
    query_id: str
    tenant_id: str
    question: str
    started_perf: float
    live_schema: dict[str, list[str]]
    schema_context: str
    generated_sql: str
    safe_sql: str
    rows: list[dict[str, Any]]
    answer: str
    status: str
    guardrail_reason: str
    attempts: int


class RealtimeDBAgent:
    """Multi-tenant, schema-aware, zero-trust LangGraph SQL agent (reusable singleton)."""

    def __init__(self, on_progress: ProgressHook = None, adapter: DatabaseAdapter | None = None) -> None:
        self.audit = DBAuditLog()
        self.db: DatabaseAdapter = adapter or create_adapter()
        self.redactor = PIIRedactor()
        self.llm = MultiLLMRouter(on_telemetry=self._on_llm_tel)
        self._default_progress = on_progress
        self.graph = self._build_graph()

    async def get_schema(self, tenant_id: str) -> dict[str, list[str]]:
        key = (tenant_id, self.db.identity)
        now = time.monotonic()
        cached = _SCHEMA_CACHE.get(key)
        if cached and (now - cached[0]) < _SCHEMA_TTL_SECONDS:
            return {k: list(v) for k, v in cached[1].items()}
        live = await self.db.introspect(tenant_id)
        _SCHEMA_CACHE[key] = (now, {k: list(v) for k, v in live.items()})
        return live

    async def get_schema_context(self, tenant_id: str, live_schema: dict[str, list[str]]) -> str:
        key = (tenant_id, self.db.identity)
        now = time.monotonic()
        cached = _SCHEMA_CTX_CACHE.get(key)
        if cached and (now - cached[0]) < _SCHEMA_TTL_SECONDS:
            return cached[1]
        ctx = await self.db.introspect_context(tenant_id, live_schema)
        _SCHEMA_CTX_CACHE[key] = (now, ctx)
        return ctx

    async def _on_llm_tel(self, ev: dict[str, Any]) -> None:
        qid = _cv_query_id.get()
        if qid:
            self.audit.log_telemetry(
                query_id=qid,
                stage=ev["stage"],
                provider=ev["provider"],
                model=ev["model"],
                duration_ms=ev["duration_ms"],
                input_tokens=ev["input_tokens"],
                output_tokens=ev["output_tokens"],
                tokens_per_sec=ev["tokens_per_sec"],
                estimated_cost_usd=ev["estimated_cost_usd"],
            )
        hook = _cv_progress.get() or self._default_progress
        if hook is not None:
            await hook({"stage": "telemetry", "telemetry": ev})

    async def _emit(self, stage: str, message: str, extra: dict[str, Any] | None = None) -> None:
        payload = {"stage": stage, "message": message}
        if extra:
            payload.update(extra)
        hook = _cv_progress.get() or self._default_progress
        if hook is not None:
            await hook(payload)

    async def close(self) -> None:
        await self.db.close()

    def _build_graph(self):
        g = StateGraph(DBState)
        g.add_node("intent_gatekeeper", self._node_intent_gatekeeper)
        g.add_node("load_metadata", self._node_load_metadata)
        g.add_node("generate_sql", self._node_generate_sql)
        g.add_node("validate_sql", self._node_validate_sql)
        g.add_node("execute_sql", self._node_execute_sql)
        g.add_node("finalize_answer", self._node_finalize_answer)

        g.set_entry_point("intent_gatekeeper")
        g.add_conditional_edges(
            "intent_gatekeeper",
            lambda s: "blocked" if s["status"] == "blocked" else "ok",
            {"blocked": "finalize_answer", "ok": "load_metadata"},
        )
        g.add_conditional_edges(
            "load_metadata",
            lambda s: "empty" if not s["live_schema"] else "ok",
            {"empty": "finalize_answer", "ok": "generate_sql"},
        )
        g.add_edge("generate_sql", "validate_sql")
        g.add_conditional_edges(
            "validate_sql",
            self._route_after_validate,
            {"execute": "execute_sql", "retry": "generate_sql", "blocked": "finalize_answer"},
        )
        g.add_conditional_edges(
            "execute_sql",
            self._route_after_execute,
            {"done": "finalize_answer", "retry": "generate_sql"},
        )
        g.add_edge("finalize_answer", END)
        return g.compile()

    async def _node_intent_gatekeeper(self, state: DBState) -> dict[str, Any]:
        policy: TenantPolicy = get_policy(state["tenant_id"])
        await self._emit("intent_gatekeeper", f"Checking tenant scope & PII rules for '{policy.display_name}'...")

        q_low = state["question"].lower()
        if re.search(r"\bupdate\s+\w+\s+set\b", q_low) or re.search(
            r"(\bselect\b.+\bfrom\b|\bunion\b\s+(all\s+)?\bselect\b|\bpg_sleep\s*\(|--|/\*|\b1\s*=\s*1\b)",
            q_low,
        ):
            reason = "Blocked: Raw SQL queries are not permitted in the chat input; please ask in plain English."
            return {"status": "blocked", "guardrail_reason": reason, "answer": reason}
        for term in SENSITIVE_TERMS_GLOBAL:
            t_clean = term.strip()
            if t_clean == "ssn" and "ssn_encrypted_or_raw" in policy.masked_columns:
                continue
            if t_clean == "treatment" and "er_treatment" in policy.approved_columns.get("osha_incidents", set()):
                continue
            if re.search(rf"(?<!\w){re.escape(t_clean)}(?!\w)", q_low):
                reason = "Blocked: Access to sensitive PII/PHI or write operations is strictly prohibited."
                return {
                    "status": "blocked",
                    "guardrail_reason": reason,
                    "answer": f"I cannot answer that request. {reason}",
                }

        for kw in policy.restricted_keywords:
            if re.search(rf"(?<!\w){re.escape(kw.strip())}(?!\w)", q_low):
                reason = f"Blocked: '{kw}' is outside '{policy.display_name}' authorized scope."
                return {"status": "blocked", "guardrail_reason": reason, "answer": reason}

        return {"status": "checking"}

    async def _node_load_metadata(self, state: DBState) -> dict[str, Any]:
        t0 = time.perf_counter()
        live = await self.get_schema(state["tenant_id"])
        if live:
            col_types, fks, enum_hints = await self.db.introspect_metadata_parts(state["tenant_id"], live)
            table_oids, col_attnums = await self.db.introspect_pg_ids(live)
            dictionary, drift = sync_dictionary_with_live_schema(
                live, col_types, fks, table_oids=table_oids, col_attnums=col_attnums
            )
            if drift:
                invalidate_query_cache()
                self.audit.log_telemetry(
                    query_id=state["query_id"],
                    stage="schema_drift",
                    detail="; ".join(drift[:5]),
                )
                await self._emit("schema_drift", f"Schema change flagged for approval: {'; '.join(drift[:3])}")
            schema_ctx, selected_tbls = retrieve_relevant_context(
                state["question"], live, dictionary=dictionary, enum_hints=enum_hints, top_k=3
            )
        else:
            schema_ctx, selected_tbls = "", []
        dt_ms = (time.perf_counter() - t0) * 1000.0
        self.audit.log_telemetry(
            query_id=state["query_id"],
            stage="load_metadata",
            duration_ms=dt_ms,
            detail=f"Visible={len(live)} | Top-K={selected_tbls}",
        )
        if not live:
            reason = "No authorized tables are currently available in the live database."
            return {
                "live_schema": {},
                "schema_context": "",
                "status": "out_of_scope",
                "guardrail_reason": reason,
                "answer": reason,
            }
        await self._emit(
            "load_metadata",
            f"Live schema loaded ({len(live)} authorized; Top-K sent to AI: {', '.join(selected_tbls)})",
        )
        return {"live_schema": live, "schema_context": schema_ctx}

    async def _node_generate_sql(self, state: DBState) -> dict[str, Any]:
        policy = get_policy(state["tenant_id"])
        schema_desc = state.get("schema_context") or "\n".join(
            f"- {tbl}({', '.join(cols)})" for tbl, cols in state["live_schema"].items()
        )
        dialect_label = "PostgreSQL" if self.db.dialect == "postgres" else "SQLite"
        system = (
            f"You are an enterprise {dialect_label} SELECT query generator.\n"
            f"Active Tenant: {policy.display_name}\n"
            f"ONLY use these authorized tables and exact column names:\n{schema_desc}\n\n"
            "Rules:\n"
            "1. Generate ONE read-only SELECT query. NEVER use SELECT * — ALWAYS list explicit column names that exist in the schema above. Use exact table names from the schema (never misspell them). Prefer full table names (`osha_incidents.injury_description`) WITHOUT aliases (`AS o`), OR if you use an alias `FROM tbl AS t`, use ONLY `t.col` (never `tbl.col`).\n"
            "2. Do NOT add a WHERE tenant_id = ... clause — the security layer injects tenant_id automatically.\n"
            "3. Only JOIN another table when you need a column that does NOT exist on your primary table (do NOT add unnecessary JOINs). When joining, use the exact Foreign Keys listed above.\n"
            "4. Filter & comparison rules:\n"
            "   - For natural-language site/facility/city/department names (e.g., 'Austin plant', 'Austin', 'Dallas Hub', 'Chennai'), filter on the parent table's `name` or `city` using partial case-insensitive matching (`ILIKE '%Austin%'` in PostgreSQL / `LIKE '%Austin%'` in SQLite). NEVER match `site_code` or `*_code` unless the user explicitly gives a code like `PLT-AUSTIN` or `EMP-102`.\n"
            "   - For ALL text/enum equality or IN (...) filters (`status`, `priority`, `outcome`, `injury_classification`), ALWAYS wrap the column in `LOWER(...)` with lowercase literals (e.g., `LOWER(priority) IN ('high', 'critical')`, `LOWER(status) <> 'completed'`).\n"
            "   - For 'open', 'pending', or 'active' status filters on tasks/CAPAs, use `LOWER(status) <> 'completed'` (or `LOWER(status) IN ('open', 'pending', 'in progress', 'overdue')`), NOT `status = 'Open'`.\n"
            "   - For 'compare ... across sites/departments' questions, ALWAYS JOIN the parent table and SELECT its `name` column along with the metric (using GROUP BY if aggregating).\n"
            "   - NEVER compare a non-UUID string (like `'2026-PRIV-01'` or `'EMP-102'`) to a `:uuid` column (`id`, `incident_id`, `employee_id`); match `:text` / `:character varying` columns (such as `case_number`, `confidential_case_number`, `employee_code`) instead.\n"
            "5. ONLY if the user's question asks about a table/topic NOT in the authorized schema above, return an empty string '' — "
            "NEVER substitute an unrelated table or approximate a missing metric when the needed table is absent from the schema above."
        )
        if "full_name" in policy.exempt_global_blocked:
            redacted_q, redact_count = state["question"], 0
        else:
            redacted_q, redact_count = await self.redactor.aredact(state["tenant_id"], state["question"])
        if redact_count:
            self.audit.log_telemetry(
                query_id=state["query_id"],
                stage="pii_redaction",
                detail=f"Redacted {redact_count} PII tokens before LLM",
            )
        user = f"Question: {redacted_q}"
        if state.get("guardrail_reason") and state["attempts"] > 0:
            user += f"\nPrevious error to fix: {state['guardrail_reason']}"

        active_model = settings.local_llm_model if settings.local_llm_enabled else settings.gemini_model
        active_prov = "local" if settings.local_llm_enabled else "cloud"
        await self._emit(
            "generate_sql",
            f"Calling {active_prov}:{active_model} (attempt {state['attempts'] + 1}) with live schema...",
        )
        gen = await self.llm.ainvoke_structured(system, user, SQLGeneration, stage="generate_sql")
        await self._emit("generate_sql", f"Generated candidate SQL: {gen.sql}")
        return {"generated_sql": gen.sql, "attempts": state["attempts"] + 1}

    async def _node_validate_sql(self, state: DBState) -> dict[str, Any]:
        policy = get_policy(state["tenant_id"])
        is_safe, safe_sql, reason = validate_and_rewrite_sql(
            state["generated_sql"], policy, state["live_schema"], dialect=self.db.dialect
        )
        self.audit.log_telemetry(
            query_id=state["query_id"],
            stage="sql_guard",
            detail=f"{'PASS' if is_safe else 'BLOCK'}: {reason}",
        )
        if is_safe:
            await self._emit("validate_sql", f"AST Guardrail PASSED -> {safe_sql}")
            return {"safe_sql": safe_sql, "status": "validated", "guardrail_reason": reason}

        await self._emit("validate_sql", f"AST Guardrail BLOCKED -> {reason}")
        return {"safe_sql": "", "status": "invalid_sql", "guardrail_reason": reason}

    def _route_after_validate(self, state: DBState) -> str:
        if state["status"] == "validated":
            return "execute"
        if not (state.get("generated_sql") or "").strip():
            return "blocked"
        reason = state["guardrail_reason"]
        if any(
            marker in reason
            for marker in ("Security Violation", "Scope Violation", "strictly prohibited", "globally blocked")
        ):
            return "blocked"
        if "Access Denied" in reason and "not on the approved column allowlist" not in reason:
            return "blocked"
        if state["attempts"] < 2:
            return "retry"
        return "blocked"

    async def _node_execute_sql(self, state: DBState) -> dict[str, Any]:
        t0 = time.perf_counter()
        policy = get_policy(state["tenant_id"])
        try:
            rows = await self.db.execute(state["safe_sql"], policy)
            # Strip any blocked columns defensively before rows enter state/LLM/cache
            blocked_cols = get_effective_blocked_columns(policy)
            rows = [
                {k: v for k, v in r.items() if k.lower() not in blocked_cols}
                for r in rows
            ]
            source_map = extract_result_source_columns(state["safe_sql"], dialect=self.db.dialect)
            rows = await self.redactor.aredact_rows(policy, rows, source_map=source_map)
            dt_ms = (time.perf_counter() - t0) * 1000.0
            self.audit.log_telemetry(
                query_id=state["query_id"],
                stage="execute_sql",
                duration_ms=dt_ms,
                detail=f"Returned {len(rows)} rows",
            )
            await self._emit("execute_sql", f"Read-only query returned {len(rows)} rows ({dt_ms:.1f} ms)")
            if (
                state["attempts"] < 2
                and (not rows or all(all(v is None for v in r.values()) for r in rows))
                and "WHERE" in state["safe_sql"].upper()
            ):
                return {
                    "rows": rows,
                    "status": "retry_empty",
                    "guardrail_reason": (
                        f"Previous SQL ({state['safe_sql']}) returned 0 rows or NULL. "
                        "Broaden string filters using ILIKE '%keyword%' (or LIKE) on `name` or `city` columns "
                        "instead of exact '=' or `*_code` columns, and for open/active items use LOWER(status) <> 'completed'."
                    ),
                }
            return {"rows": rows, "status": "executed"}
        except Exception as exc:
            logger.warning("SQL execution error (timeout or schema drift): %s", exc)
            err_hint = (
                f"PostgreSQL execution error on `{state['safe_sql']}`: {str(exc)[:180]}. "
                "Fix the table name or alias (if you used `FROM tbl AS t`, reference `t.col`, NOT `tbl.col`)."
                if state["attempts"] < 2
                else "Schema/Execution notice: requested table or column is unavailable in current scope."
            )
            return {
                "rows": [],
                "status": "exec_error",
                "guardrail_reason": err_hint,
            }

    def _route_after_execute(self, state: DBState) -> str:
        if state["status"] == "executed":
            return "done"
        if state["attempts"] < 2:
            return "retry"
        return "done"

    @staticmethod
    def _send_escalation_webhook(esc_id: str, tenant_id: str, query_id: str, reason: str) -> None:
        import httpx

        url = settings.escalation_webhook_url
        if not url.startswith(("https://", "http://")):
            logger.warning("Ignored invalid escalation webhook scheme for %s", esc_id)
            return
        try:
            httpx.post(
                url,
                json={"escalation_id": esc_id, "tenant_id": tenant_id, "query_id": query_id, "reason": reason[:200]},
                timeout=3.0,
            )
        except Exception as exc:
            logger.warning("Escalation webhook failed for %s: %s", esc_id, exc)

    async def _node_finalize_answer(self, state: DBState) -> dict[str, Any]:
        if state["status"] in ("blocked", "invalid_sql", "out_of_scope", "exec_error"):
            reason = state.get("guardrail_reason", "")
            is_oos = state["status"] in ("out_of_scope", "exec_error") or (
                state["status"] == "invalid_sql" and not (state.get("generated_sql") or "").strip()
            )
            if state["status"] == "blocked":
                answer = state.get("answer") or f"Blocked: {reason}"
            elif is_oos:
                esc_id = f"esc_{uuid.uuid4().hex[:8]}"
                recorded = self.audit.record_escalation(
                    escalation_id=esc_id,
                    tenant_id=state["tenant_id"],
                    query_id=state["query_id"],
                    question=state["question"],
                    reason=reason or "Out of authorized scope or missing table",
                )
                if recorded and settings.escalation_webhook_url:
                    await asyncio.to_thread(
                        self._send_escalation_webhook,
                        esc_id,
                        state["tenant_id"],
                        state["query_id"],
                        reason,
                    )
                if recorded:
                    answer = (
                        "I checked the database, and that information is not available in your authorized scope. "
                        f"This request has been passed to the appropriate team (Reference: {esc_id})."
                    )
                else:
                    answer = "I checked the database, and that information is not available in your authorized scope."
            else:
                answer = state.get("answer") or (
                    f"I cannot complete that request from the database: {reason}"
                )
        else:
            rows = state.get("rows", [])
            if not rows or all(all(v is None for v in r.values()) for r in rows):
                answer = "I checked the database, and no matching records were found in your authorized scope."
            elif len(rows) == 1 and len(rows[0]) == 1 and (
                isinstance(next(iter(rows[0].values())), (int, float))
                or str(next(iter(rows[0].values()))).replace(".", "", 1).isdigit()
            ):
                k, v = next(iter(rows[0].items()))
                label = k.replace("_", " ").strip().capitalize()
                if any(tok in k.lower() for tok in ("budget", "usd", "cost", "amount", "revenue")):
                    val_str = f"${float(v):,.2f}"
                else:
                    val_str = str(v)
                answer = f"{label}: {val_str}."
                self.audit.log_telemetry(
                    query_id=state["query_id"],
                    stage="deterministic_answer",
                    duration_ms=0.1,
                    detail="Formatted 1-row scalar result directly",
                )
                await self._emit(
                    "finalize_answer",
                    "Formatted 1-row scalar result deterministically (0 LLM tokens, zero hallucination)",
                )
            elif len(rows) <= 20 and not any(
                c.lower() in ("injury_description", "sanitized_description", "confidential_medical_notes", "summary_notes")
                for c in rows[0]
            ):
                lines = []
                for r in rows:
                    parts = []
                    for k, v in r.items():
                        if v is None:
                            continue
                        if any(tok in k.lower() for tok in ("budget", "usd", "cost", "amount", "revenue")):
                            try:
                                parts.append(f"{k}: ${float(v):,.2f}")
                                continue
                            except Exception:
                                pass
                        parts.append(f"{k}: {v}")
                    if parts:
                        lines.append("- " + " | ".join(parts))
                answer = "\n".join(lines) if lines else "No matching records found."
                self.audit.log_telemetry(
                    query_id=state["query_id"],
                    stage="deterministic_answer",
                    duration_ms=0.1,
                    detail=f"Formatted {len(rows)} structured row(s) directly (0 LLM tokens)",
                )
                await self._emit(
                    "finalize_answer",
                    f"Formatted {len(rows)} structured row(s) deterministically (0 extra LLM tokens, zero hallucination)",
                )
            else:
                policy = get_policy(state["tenant_id"])
                system = (
                    "You are a strict enterprise database assistant.\n"
                    f"AUTHORIZED SCOPE: All 'Live DB Rows' below are already strictly filtered and verified for {policy.display_name} ({policy.forced_filters}).\n"
                    "STRICT ZERO-HALLUCINATION RULES:\n"
                    "1. Answer in clear, polite plain English (concise sentences or bullet points — NEVER output raw JSON).\n"
                    "2. Use ONLY the exact values present in 'Live DB Rows' below. NEVER use outside knowledge, NEVER guess, and NEVER invent numbers, dates, or names.\n"
                    "3. If a requested detail is null or missing in 'Live DB Rows', explicitly state that it is not recorded in the database.\n"
                    "4. ALWAYS state the exact values, counts, or rows from 'Live DB Rows' directly (including 0 if a count is 0), and do not duplicate rows."
                )
                if "full_name" in policy.exempt_global_blocked:
                    redacted_q = state["question"]
                else:
                    redacted_q, _ = await self.redactor.aredact(state["tenant_id"], state["question"])
                user = f"Question: {redacted_q}\nLive DB Rows:\n{json.dumps(rows, separators=(',', ':'))}"
                await self._emit(
                    "finalize_answer",
                    f"Synthesizing grounded plain-English answer from {len(rows)} redacted DB row(s)...",
                )
                raw_answer = await self.llm.ainvoke_text(system, user, stage="grounded_answer")
                answer, used_fallback = verify_and_ground_answer(raw_answer, rows, redacted_q)
                if used_fallback:
                    state["status"] = "grounding_fallback"
                    self.audit.log_telemetry(
                        query_id=state["query_id"],
                        stage="grounding_fallback",
                        detail="Discarded unsupported LLM answer; used deterministic row template",
                    )

        total_ms = (time.perf_counter() - state["started_perf"]) * 1000.0
        self.audit.record_query(
            query_id=state["query_id"],
            tenant_id=state["tenant_id"],
            question=state["question"],
            generated_sql=state.get("generated_sql", ""),
            safe_sql=state.get("safe_sql", ""),
            status=state["status"],
            guardrail_reason=state.get("guardrail_reason", ""),
            row_count=len(state.get("rows", [])),
            duration_ms=total_ms,
        )
        return {"answer": answer}

    async def ask(self, tenant_id: str, question: str, on_progress: ProgressHook = None) -> DBState:
        qid = uuid.uuid4().hex[:10]
        t_qid = _cv_query_id.set(qid)
        t_prog = _cv_progress.set(on_progress or self._default_progress)
        try:
            cache_key = (tenant_id, " ".join(question.lower().split()))
            now = time.monotonic()
            cached = _ANSWER_CACHE.get(cache_key)
            if cached and (now - cached[0]) < _ANSWER_TTL_SECONDS:
                _ANSWER_CACHE.move_to_end(cache_key)
                res = dict(cached[1])
                res["query_id"] = qid
                self.audit.record_query(
                    query_id=qid,
                    tenant_id=tenant_id,
                    question=question,
                    generated_sql=res.get("generated_sql", ""),
                    safe_sql=res.get("safe_sql", ""),
                    status="cache_hit",
                    guardrail_reason="Served from bounded LRU cache",
                    row_count=len(res.get("rows", [])),
                    duration_ms=0.1,
                )
                await self._emit("cache_hit", "Returned cached verified result (0 LLM tokens used)")
                return res  # type: ignore[return-value]

            initial: DBState = {
                "query_id": qid,
                "tenant_id": tenant_id,
                "question": question,
                "started_perf": time.perf_counter(),
                "live_schema": {},
                "schema_context": "",
                "generated_sql": "",
                "safe_sql": "",
                "rows": [],
                "answer": "",
                "status": "started",
                "guardrail_reason": "",
                "attempts": 0,
            }
            res = await self.graph.ainvoke(initial)
            if res.get("status") == "executed":
                _ANSWER_CACHE[cache_key] = (now, dict(res))
                _ANSWER_CACHE.move_to_end(cache_key)
                while len(_ANSWER_CACHE) > _ANSWER_CACHE_MAX:
                    _ANSWER_CACHE.popitem(last=False)
            return res
        finally:
            _cv_query_id.reset(t_qid)
            _cv_progress.reset(t_prog)
