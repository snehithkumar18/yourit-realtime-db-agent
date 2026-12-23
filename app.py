"""FastAPI + SSE backend for YourIT Real-Time Multi-Tenant Database Agent."""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from sse_starlette.sse import EventSourceResponse

from src.auth import (
    Principal,
    require_admin_principal,
    require_principal,
    validate_auth_config,
)
from src.config import BASE_DIR, settings, validate_runtime_config
from src.db_graph import RealtimeDBAgent, invalidate_query_cache
from src.db_setup import init_enterprise_db
from src.governance import (
    get_effective_blocked_columns,
    get_policy,
    invalidate_schema_cache,
)

logger = logging.getLogger(__name__)

validate_runtime_config()
if settings.active_backend == "sqlite":
    init_enterprise_db()
validate_auth_config()

_agent: RealtimeDBAgent | None = None
_background_tasks: set[asyncio.Task[Any]] = set()
_RATE_WINDOW_SEC = 60.0
_RATE_MAX_REQ = 20
_principal_hits: dict[str, deque[float]] = defaultdict(deque)
_ip_hits: dict[str, deque[float]] = defaultdict(deque)
_IP_RATE_MAX_REQ = 60
_inflight_by_tenant: dict[str, int] = defaultdict(int)


def _get_client_ip(request: Request) -> str:
    peer = request.client.host if request.client else "unknown"
    if peer in settings.trusted_proxies:
        xff = request.headers.get("x-forwarded-for", "")
        if xff:
            return xff.split(",")[0].strip()
    return peer


def _check_ip_rate_limit(client_ip: str) -> None:
    now = time.monotonic()
    q = _ip_hits[client_ip]
    while q and (now - q[0]) > _RATE_WINDOW_SEC:
        q.popleft()
    if len(q) >= _IP_RATE_MAX_REQ:
        _METRICS["ip_rate_limit_rejections"] += 1
        raise HTTPException(status_code=429, detail="Too many requests from IP.")
    q.append(now)
_MAX_INFLIGHT_PER_TENANT = 4
_DAILY_TOKEN_BUDGET = 200_000
_METRICS: dict[str, int] = defaultdict(int)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global _agent
    _agent = RealtimeDBAgent()
    await _agent.db.startup_check()
    _agent.audit.purge_old_audits()
    try:
        yield
    finally:
        if _agent is not None:
            await _agent.close()


app = FastAPI(title="YourIT Real-Time Multi-Tenant DB Agent", version="1.3.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    if request.url.path.startswith("/api/"):
        try:
            _check_ip_rate_limit(_get_client_ip(request))
        except HTTPException as exc:
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; frame-ancestors 'none'; base-uri 'self'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.get("/healthz")
async def healthz() -> JSONResponse:
    return JSONResponse({"status": "ok"})


@app.get("/readyz")
async def readyz() -> JSONResponse:
    try:
        agent = _get_agent()
        await agent.db.introspect("chennai_hotels")
        if not settings.gemini_api_key and not settings.groq_api_key:
            return JSONResponse({"status": "not_ready"}, status_code=503)
        return JSONResponse({"status": "ready"})
    except Exception:
        return JSONResponse({"status": "not_ready"}, status_code=503)


@app.get("/metrics")
async def metrics() -> PlainTextResponse:
    lines = [
        "# TYPE yourit_requests_total counter",
        *(f'yourit_metric_total{{name="{k}"}} {v}' for k, v in sorted(_METRICS.items())),
    ]
    return PlainTextResponse("\n".join(lines) + "\n")


def _get_agent() -> RealtimeDBAgent:
    global _agent
    if _agent is None:
        _agent = RealtimeDBAgent()
    return _agent


def _check_rate_limit(subject: str) -> None:
    now = time.monotonic()
    q = _principal_hits[subject]
    while q and (now - q[0]) > _RATE_WINDOW_SEC:
        q.popleft()
    if len(q) >= _RATE_MAX_REQ:
        raise HTTPException(status_code=429, detail="Rate limit exceeded (max 20 queries/minute).")
    q.append(now)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(..., min_length=1, max_length=500)


class MutateRequest(BaseModel):
    action: str


class TTSRequest(BaseModel):
    text: str


class DBWriteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    table: str = Field(..., min_length=1, max_length=64)
    data: dict[str, Any] = Field(default_factory=dict)
    row_id: int | None = None


class NLWriteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    instruction: str = Field(..., min_length=3, max_length=300)


class WritePlan(BaseModel):
    action: Literal["insert", "update", "delete", "unsupported"]
    table: str = ""
    row_id: int | None = None
    match_column: str = ""
    match_value: str = ""
    data: dict[str, Any] = Field(default_factory=dict)
    reason: str = ""


@app.get("/")
async def home() -> FileResponse:
    return FileResponse(BASE_DIR / "static" / "index.html")


@app.get("/db-console")
async def db_console() -> FileResponse:
    if not settings.db_console_enabled:
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(BASE_DIR / "static" / "db_console.html")


@app.get("/api/me")
async def get_me(principal: Principal = Depends(require_principal)) -> JSONResponse:
    p = get_policy(principal.tenant_id)
    live_schema = await _get_agent().get_schema(p.tenant_id)
    return JSONResponse(
        {
            "subject": principal.subject,
            "tenant_id": p.tenant_id,
            "display_name": p.display_name,
            "description": p.description,
            "live_schema": live_schema,
            "forced_filters": p.forced_filters,
            "demo_mode": settings.demo_mode,
        }
    )


@app.get("/api/audits")
async def list_audits(principal: Principal = Depends(require_principal)) -> JSONResponse:
    return JSONResponse(
        {"audits": _get_agent().audit.list_audits(limit=30, tenant_id=principal.tenant_id)}
    )


@app.get("/api/audits/{query_id}/telemetry")
async def get_audit_telemetry(query_id: str, principal: Principal = Depends(require_principal)) -> JSONResponse:
    events = _get_agent().audit.get_query_telemetry(query_id, principal.tenant_id)
    if events is None:
        raise HTTPException(status_code=404, detail="Audit record not found in your tenant scope.")
    return JSONResponse({"query_id": query_id, "events": events})


def _validate_write_table_and_cols(
    tenant_id: str, table: str, cols: list[str], live_schema: dict[str, list[str]]
) -> tuple[str, list[str]]:
    """Enforce exact same tenant, approved-column, and blocked-column policies on DB writes."""
    policy = get_policy(tenant_id)
    tlow = table.strip().lower()
    if tlow in policy.blocked_tables or tlow not in {k.lower() for k in live_schema}:
        raise HTTPException(status_code=403, detail=f"Table '{tlow}' is not writable in your tenant scope.")
    real_tbl = next(k for k in live_schema if k.lower() == tlow)
    allowed_cols = {c.lower() for c in live_schema[real_tbl]}
    blocked_cols = get_effective_blocked_columns(policy)
    forced_keys = {k.lower() for k in policy.forced_filters}
    clean_cols: list[str] = []
    for c in cols:
        clow = c.strip().lower()
        if clow in forced_keys:
            continue  # Server forces tenant_id/city; ignore client-supplied scope cols
        if clow in blocked_cols or clow not in allowed_cols:
            raise HTTPException(status_code=403, detail=f"Column '{clow}' is restricted or unapproved.")
        clean_cols.append(clow)
    return real_tbl, clean_cols


def _pk_column(table: str, cols: list[str]) -> str:
    for c in cols:
        if c.endswith("_id") and c != "tenant_id" and c != "hotel_id" and c != "patient_id":
            return c
    return cols[0]


def _require_db_console() -> None:
    if not settings.db_console_enabled:
        raise HTTPException(status_code=404, detail="Not found")
    if settings.active_backend != "sqlite":
        raise HTTPException(status_code=501, detail="DB console writes are enabled for local SQLite POC.")


def _validate_and_coerce_write(
    conn: sqlite3.Connection,
    tenant_id: str,
    table: str,
    data: dict[str, Any],
    is_insert: bool,
) -> tuple[str, list[str], dict[str, Any]]:
    """Validate column names, types, NOT NULL required fields, and tenant-scoped FK references."""
    policy = get_policy(tenant_id)
    live_schema_sync = {
        r[0]: [c[1] for c in conn.execute(f'PRAGMA table_info("{r[0]}")').fetchall()]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()
    }
    if table.strip().lower() not in {t.lower() for t in live_schema_sync}:
        raise HTTPException(status_code=403, detail=f"Table '{table}' is not available.")

    info = conn.execute(f'PRAGMA table_info("{table}")').fetchall()
    col_types = {r[1].lower(): str(r[2] or "TEXT").upper() for r in info}
    forced_l = {k.lower() for k in policy.forced_filters}
    required = [
        r[1].lower()
        for r in info
        if r[3] == 1 and r[5] == 0 and r[1].lower() not in forced_l
    ]

    coerced: dict[str, Any] = {}
    for k, v in data.items():
        kl = k.strip().lower()
        if kl in forced_l:
            continue
        ctype = col_types.get(kl, "TEXT")
        if "INT" in ctype:
            if isinstance(v, bool) or not isinstance(v, (int, str)):
                raise HTTPException(status_code=400, detail=f"Column '{kl}' requires an integer.")
            if isinstance(v, str):
                try:
                    v = int(v.strip())
                except ValueError as exc:
                    raise HTTPException(status_code=400, detail=f"Column '{kl}' requires an integer.") from exc
        else:
            if v is None or str(v).strip() == "":
                raise HTTPException(status_code=400, detail=f"Column '{kl}' cannot be empty.")
            v = str(v).strip()

        # Verify FK references stay within tenant scope and exist
        if kl == "hotel_id" and table.lower() != "hotels":
            row = conn.execute(
                "SELECT 1 FROM hotels WHERE hotel_id = ? AND tenant_id = ? AND city = ?",
                (v, policy.forced_filters.get("tenant_id", ""), policy.forced_filters.get("city", "")),
            ).fetchone()
            if not row:
                raise HTTPException(status_code=400, detail=f"Referenced hotel_id={v} does not exist in your tenant scope.")
        if kl == "patient_id" and table.lower() != "patients":
            row = conn.execute(
                "SELECT 1 FROM patients WHERE patient_id = ? AND tenant_id = ?",
                (v, policy.forced_filters.get("tenant_id", "")),
            ).fetchone()
            if not row:
                raise HTTPException(status_code=400, detail=f"Referenced patient_id={v} does not exist in your tenant scope.")

        coerced[kl] = v

    if is_insert:
        missing = [c for c in required if c not in coerced]
        if missing:
            raise HTTPException(status_code=400, detail=f"Missing required field(s): {', '.join(missing)}.")

    return table, list(coerced.keys()), coerced


@app.get("/api/db/records")
async def db_list_records(
    table: str, principal: Principal = Depends(require_admin_principal)
) -> JSONResponse:
    _require_db_console()
    agent = _get_agent()
    live_schema = await agent.get_schema(principal.tenant_id)
    real_tbl, _ = _validate_write_table_and_cols(principal.tenant_id, table, [], live_schema)
    policy = get_policy(principal.tenant_id)
    cols = live_schema[real_tbl]
    where_parts = [f'"{k}" = ?' for k in policy.forced_filters]
    params = list(policy.forced_filters.values())
    sql = f'SELECT {", ".join(f"""\"{c}\"""" for c in cols)} FROM "{real_tbl}" WHERE {" AND ".join(where_parts)} LIMIT 50'
    conn = sqlite3.connect(f"file:{settings.db_path}?mode=ro", uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()
    return JSONResponse({"table": real_tbl, "columns": cols, "pk": _pk_column(real_tbl, cols), "rows": rows})


@app.post("/api/db/records")
async def db_insert_record(
    req: DBWriteRequest, principal: Principal = Depends(require_admin_principal)
) -> JSONResponse:
    _check_rate_limit(principal.subject)
    _require_db_console()
    t0 = time.perf_counter()
    agent = _get_agent()
    live_schema = await agent.get_schema(principal.tenant_id)
    try:
        real_tbl, clean_cols = _validate_write_table_and_cols(
            principal.tenant_id, req.table, list(req.data.keys()), live_schema
        )
    except HTTPException as exc:
        agent.audit.record_query(
            f"w_{uuid.uuid4().hex[:8]}", principal.tenant_id, f"INSERT {req.table}", "", "", "db_write_blocked", str(exc.detail), 0, 0.1
        )
        raise
    if not clean_cols:
        raise HTTPException(status_code=400, detail="Provide at least one approved column in data.")
    policy = get_policy(principal.tenant_id)
    conn = sqlite3.connect(settings.db_path, timeout=5.0)
    try:
        _, clean_cols, coerced = _validate_and_coerce_write(
            conn, principal.tenant_id, real_tbl, {c: req.data[c] for c in clean_cols}, is_insert=True
        )
        insert_cols = clean_cols + list(policy.forced_filters.keys())
        insert_vals = [coerced[c] for c in clean_cols] + list(policy.forced_filters.values())
        placeholders = ", ".join("?" for _ in insert_cols)
        sql = f'INSERT INTO "{real_tbl}" ({", ".join(f"""\"{c}\"""" for c in insert_cols)}) VALUES ({placeholders})'
        cur = conn.execute(sql, insert_vals)
        conn.commit()
        new_id = cur.lastrowid
    except sqlite3.Error as exc:
        raise HTTPException(status_code=400, detail=f"Invalid write request: {exc}") from exc
    finally:
        conn.close()
    invalidate_schema_cache()
    invalidate_query_cache()
    dt_ms = (time.perf_counter() - t0) * 1000.0
    agent.audit.record_query(
        f"w_{uuid.uuid4().hex[:8]}", principal.tenant_id, f"INSERT {real_tbl}", sql, sql, "db_write", f"Inserted row_id={new_id}", 1, dt_ms
    )
    return JSONResponse({"message": f"Inserted row {new_id} into {real_tbl}", "row_id": new_id})


@app.patch("/api/db/records")
async def db_update_record(
    req: DBWriteRequest, principal: Principal = Depends(require_admin_principal)
) -> JSONResponse:
    _check_rate_limit(principal.subject)
    _require_db_console()
    if req.row_id is None:
        raise HTTPException(status_code=400, detail="row_id is required for update.")
    t0 = time.perf_counter()
    agent = _get_agent()
    live_schema = await agent.get_schema(principal.tenant_id)
    try:
        real_tbl, clean_cols = _validate_write_table_and_cols(
            principal.tenant_id, req.table, list(req.data.keys()), live_schema
        )
    except HTTPException as exc:
        agent.audit.record_query(
            f"w_{uuid.uuid4().hex[:8]}", principal.tenant_id, f"UPDATE {req.table}", "", "", "db_write_blocked", str(exc.detail), 0, 0.1
        )
        raise
    if not clean_cols:
        raise HTTPException(status_code=400, detail="Provide at least one approved column to update.")
    policy = get_policy(principal.tenant_id)
    pk = _pk_column(real_tbl, live_schema[real_tbl])
    conn = sqlite3.connect(settings.db_path, timeout=5.0)
    try:
        _, clean_cols, coerced = _validate_and_coerce_write(
            conn, principal.tenant_id, real_tbl, {c: req.data[c] for c in clean_cols}, is_insert=False
        )
        set_clause = ", ".join(f'"{c}" = ?' for c in clean_cols)
        where_parts = [f'"{pk}" = ?'] + [f'"{k}" = ?' for k in policy.forced_filters]
        params = [coerced[c] for c in clean_cols] + [req.row_id] + list(policy.forced_filters.values())
        sql = f'UPDATE "{real_tbl}" SET {set_clause} WHERE {" AND ".join(where_parts)}'
        cur = conn.execute(sql, params)
        conn.commit()
        updated = cur.rowcount
    except sqlite3.Error as exc:
        raise HTTPException(status_code=400, detail=f"Invalid update request: {exc}") from exc
    finally:
        conn.close()
    if updated == 0:
        raise HTTPException(status_code=404, detail="Row not found in your tenant scope.")
    invalidate_schema_cache()
    invalidate_query_cache()
    dt_ms = (time.perf_counter() - t0) * 1000.0
    agent.audit.record_query(
        f"w_{uuid.uuid4().hex[:8]}", principal.tenant_id, f"UPDATE {real_tbl} id={req.row_id}", sql, sql, "db_write", f"Updated {updated} row(s)", updated, dt_ms
    )
    return JSONResponse({"message": f"Updated {updated} row(s) in {real_tbl}"})


@app.delete("/api/db/records")
async def db_delete_record(
    table: str, row_id: int, principal: Principal = Depends(require_admin_principal)
) -> JSONResponse:
    _check_rate_limit(principal.subject)
    _require_db_console()
    t0 = time.perf_counter()
    agent = _get_agent()
    live_schema = await agent.get_schema(principal.tenant_id)
    try:
        real_tbl, _ = _validate_write_table_and_cols(principal.tenant_id, table, [], live_schema)
    except HTTPException as exc:
        agent.audit.record_query(
            f"w_{uuid.uuid4().hex[:8]}", principal.tenant_id, f"DELETE {table}", "", "", "db_write_blocked", str(exc.detail), 0, 0.1
        )
        raise
    policy = get_policy(principal.tenant_id)
    pk = _pk_column(real_tbl, live_schema[real_tbl])
    where_parts = [f'"{pk}" = ?'] + [f'"{k}" = ?' for k in policy.forced_filters]
    params = [row_id] + list(policy.forced_filters.values())
    sql = f'DELETE FROM "{real_tbl}" WHERE {" AND ".join(where_parts)}'
    conn = sqlite3.connect(settings.db_path, timeout=5.0)
    try:
        cur = conn.execute(sql, params)
        conn.commit()
        deleted = cur.rowcount
    finally:
        conn.close()
    if deleted == 0:
        raise HTTPException(status_code=404, detail="Row not found in your tenant scope.")
    invalidate_schema_cache()
    invalidate_query_cache()
    dt_ms = (time.perf_counter() - t0) * 1000.0
    agent.audit.record_query(
        f"w_{uuid.uuid4().hex[:8]}", principal.tenant_id, f"DELETE {real_tbl} id={row_id}", sql, sql, "db_write", f"Deleted {deleted} row(s)", deleted, dt_ms
    )
    return JSONResponse({"message": f"Deleted {deleted} row(s) from {real_tbl}"})


@app.post("/api/db/nl-preview")
async def db_nl_preview(
    req: NLWriteRequest, principal: Principal = Depends(require_admin_principal)
) -> JSONResponse:
    """Convert clean English instruction into a policy-validated WritePlan preview (never commits)."""
    _check_rate_limit(principal.subject)
    _require_db_console()

    agent = _get_agent()
    live_schema = await agent.get_schema(principal.tenant_id)
    if not live_schema:
        raise HTTPException(status_code=403, detail="No writable tables in your tenant scope.")

    redacted_inst, _ = await agent.redactor.aredact(principal.tenant_id, req.instruction)
    policy = get_policy(principal.tenant_id)
    # Fetch column types, NOT NULL constraints, and 2 sample rows (approved cols only) for format/style matching
    col_types: dict[str, str] = {}
    required_cols: dict[str, list[str]] = {}
    sample_snippets: list[str] = []
    conn = sqlite3.connect(f"file:{settings.db_path}?mode=ro", uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        for t, cols in live_schema.items():
            info = conn.execute(f'PRAGMA table_info("{t}")').fetchall()
            col_types.update({f"{t}.{r[1].lower()}": str(r[2] or "TEXT").upper() for r in info})
            forced_l = {k.lower() for k in policy.forced_filters}
            req_c = [
                r[1].lower()
                for r in info
                if r[3] == 1 and r[5] == 0 and r[1].lower() not in forced_l and r[1].lower() in {c.lower() for c in cols}
            ]
            required_cols[t] = req_c
            where_p = [f'"{k}" = ?' for k in policy.forced_filters]
            s_sql = f'SELECT {", ".join(f"""\"{c}\"""" for c in cols)} FROM "{t}" WHERE {" AND ".join(where_p)} LIMIT 2'
            s_rows = [dict(r) for r in conn.execute(s_sql, list(policy.forced_filters.values())).fetchall()]
            if s_rows:
                sample_snippets.append(f"{t} sample rows: {json.dumps(s_rows)}")
    finally:
        conn.close()

    schema_desc = "\n".join(
        "- " + t + "(" + ", ".join(f"{c}:{col_types.get(t + '.' + c.lower(), 'TEXT')}" for c in cols) + ")"
        for t, cols in live_schema.items()
    )
    samples_text = "\n".join(sample_snippets)
    system = (
        "You convert a plain-English database write request into a structured WritePlan.\n"
        f"Authorized tables and column types:\n{schema_desc}\n"
        f"Existing data style examples (FOLLOW THIS EXACT FORMAT & CASING):\n{samples_text}\n\n"
        "Rules:\n"
        "1. NEVER include tenant_id or city in 'data' (server forces them).\n"
        "2. Match existing column types & formats strictly: e.g. floor/rooms/rates are pure integers (5 not '5th floor'), "
        "doctor names start with 'Dr. ' in Title Case ('Dr. Naveen'), department/hotel names are Title Case ('Urology').\n"
        "3. For update/delete by name/attribute, set match_column and match_value (or row_id if given).\n"
        "4. Only include fields the user actually provided — NEVER invent missing fields.\n"
        "5. If the request touches blocked PII/PHI, another tenant, or an unknown table, set action='unsupported' with reason."
    )
    plan: WritePlan = await agent.llm.ainvoke_structured(
        system, f"Instruction: {redacted_inst}", WritePlan, stage="nl_write_plan"
    )
    if plan.action == "unsupported" or not plan.table:
        agent.audit.record_query(
            f"wp_{uuid.uuid4().hex[:8]}", principal.tenant_id, req.instruction, "", "", "db_write_blocked", plan.reason or "Unsupported write request", 0, 0.1
        )
        raise HTTPException(status_code=403, detail=plan.reason or "Write request is outside your authorized scope.")

    try:
        real_tbl, clean_data_cols = _validate_write_table_and_cols(
            principal.tenant_id, plan.table, list(plan.data.keys()), live_schema
        )
        if plan.match_column:
            _validate_write_table_and_cols(principal.tenant_id, plan.table, [plan.match_column], live_schema)
    except HTTPException as exc:
        agent.audit.record_query(
            f"wp_{uuid.uuid4().hex[:8]}", principal.tenant_id, req.instruction, "", "", "db_write_blocked", str(exc.detail), 0, 0.1
        )
        raise

    import re as _re

    clean_data: dict[str, Any] = {}
    for c in clean_data_cols:
        val = plan.data[c]
        ctype = col_types.get(f"{real_tbl}.{c}", "TEXT")
        if "INT" in ctype and isinstance(val, str):
            m = _re.search(r"-?\d+", val)
            if not m:
                raise HTTPException(status_code=400, detail=f"Column '{c}' requires an integer (got '{val}').")
            val = int(m.group(0))
        elif isinstance(val, str):
            s = val.strip()
            if c in ("head_doctor", "doctor_name"):
                s = _re.sub(r"^dr\.?\s*", "", s, flags=_re.IGNORECASE).strip().title()
                val = f"Dr. {s}" if s else s
            elif c in ("dept_name", "hotel_name"):
                val = s.title()
            elif c == "status":
                val = s.upper()
            else:
                val = s
        clean_data[c] = val

    missing_cols: list[str] = []
    warning_msg = ""
    if plan.action == "insert":
        missing_cols = [c for c in required_cols.get(real_tbl, []) if c not in clean_data]
        if missing_cols:
            warning_msg = (
                f"Incomplete information: missing required column(s): {', '.join(missing_cols)}. "
                "Please add those details to your instruction (or use Direct Insert below if you want to customize)."
            )

    policy = get_policy(principal.tenant_id)
    pk = _pk_column(real_tbl, live_schema[real_tbl])
    before_row: dict[str, Any] | None = None
    target_row_id = plan.row_id

    if plan.action in ("update", "delete"):
        where_parts = [f'"{k}" = ?' for k in policy.forced_filters]
        params: list[Any] = list(policy.forced_filters.values())
        if target_row_id is not None:
            where_parts.append(f'"{pk}" = ?')
            params.append(target_row_id)
        elif plan.match_column and plan.match_value:
            where_parts.append(f'LOWER("{plan.match_column.lower()}") = LOWER(?)')
            params.append(str(plan.match_value))
        else:
            raise HTTPException(status_code=400, detail="Could not identify which single row to update/delete.")

        cols_sql = ", ".join(f'"{c}"' for c in live_schema[real_tbl])
        sel_sql = f'SELECT {cols_sql} FROM "{real_tbl}" WHERE {" AND ".join(where_parts)} LIMIT 2'
        conn = sqlite3.connect(f"file:{settings.db_path}?mode=ro", uri=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            matches = [dict(r) for r in conn.execute(sel_sql, params).fetchall()]
        finally:
            conn.close()
        if not matches:
            raise HTTPException(status_code=404, detail="No matching row found in your tenant scope.")
        if len(matches) > 1:
            raise HTTPException(status_code=400, detail="Multiple rows matched; please specify a unique name or row ID.")
        before_row = matches[0]
        target_row_id = int(before_row[pk])

    summary = (
        f"{plan.action.upper()} in {real_tbl}"
        + (f" ({pk}={target_row_id})" if target_row_id is not None else "")
        + (f" with {clean_data}" if clean_data else "")
    )
    return JSONResponse(
        {
            "action": plan.action,
            "table": real_tbl,
            "row_id": target_row_id,
            "data": clean_data,
            "before_row": before_row,
            "summary": summary,
            "missing_columns": missing_cols,
            "warning": warning_msg,
        }
    )


@app.post("/api/demo/mutate")
async def demo_mutate(
    req: MutateRequest, principal: Principal = Depends(require_principal)
) -> JSONResponse:
    """Live DB mutator to demonstrate real-time updates & schema drift handling (DEMO_MODE only)."""
    if not settings.demo_mode or settings.active_backend != "sqlite":
        raise HTTPException(status_code=404, detail="Not found")
    _ = principal
    conn = sqlite3.connect(settings.db_path)
    try:
        if req.action == "update_marina_rooms":
            cur = conn.execute(
                "SELECT rooms_available FROM hotels WHERE hotel_name = 'Marina Bay Grand'"
            ).fetchone()
            new_rooms = 42 if (cur and cur[0] != 42) else 18
            conn.execute(
                "UPDATE hotels SET rooms_available = ? WHERE hotel_name = 'Marina Bay Grand'",
                (new_rooms,),
            )
            conn.commit()
            return JSONResponse({"message": f"Updated Marina Bay Grand available rooms -> {new_rooms}"})

        if req.action == "add_chennai_hotel":
            conn.execute(
                "INSERT INTO hotels (tenant_id, hotel_name, city, rooms_total, rooms_available, nightly_rate_inr) VALUES (?, ?, ?, ?, ?, ?)",
                ("hotels_corp", "ECR Beachfront Suites", "Chennai", 60, 22, 7900),
            )
            conn.commit()
            return JSONResponse({"message": "Inserted new Chennai hotel: ECR Beachfront Suites (22 rooms available)"})

        if req.action == "drop_revenue_table":
            conn.execute("DROP TABLE IF EXISTS hotel_revenue")
            conn.commit()
            return JSONResponse({"message": "Dropped table 'hotel_revenue' (Schema Drift test ready)"})

        if req.action == "restore_revenue_table":
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS hotel_revenue (
                    rev_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id TEXT NOT NULL,
                    city TEXT NOT NULL,
                    month TEXT NOT NULL,
                    revenue_inr INTEGER NOT NULL
                );
                INSERT INTO hotel_revenue (tenant_id, city, month, revenue_inr)
                SELECT 'hotels_corp', 'Chennai', '2026-12', 4250000
                WHERE NOT EXISTS (SELECT 1 FROM hotel_revenue WHERE city='Chennai');
                """
            )
            conn.commit()
            return JSONResponse({"message": "Restored table 'hotel_revenue' with Chennai data"})

        if req.action == "add_promotions_table":
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS hotel_promotions (
                    promo_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id TEXT NOT NULL,
                    city TEXT NOT NULL,
                    promo_name TEXT NOT NULL,
                    discount_pct INTEGER NOT NULL
                );
                INSERT INTO hotel_promotions (tenant_id, city, promo_name, discount_pct)
                SELECT 'hotels_corp', 'Chennai', 'Winter Marina Escape', 20
                WHERE NOT EXISTS (SELECT 1 FROM hotel_promotions WHERE promo_name='Winter Marina Escape');
                """
            )
            conn.commit()
            return JSONResponse({"message": "Added new table 'hotel_promotions' (auto-discovered by live metadata!)"})

        raise HTTPException(status_code=400, detail=f"Unknown action: {req.action}")
    finally:
        invalidate_schema_cache()
        invalidate_query_cache()
        conn.close()


@app.post("/api/chat/stream")
async def chat_stream(
    req: ChatRequest, request: Request, principal: Principal = Depends(require_principal)
) -> EventSourceResponse:
    try:
        _check_rate_limit(principal.subject)
    except HTTPException:
        _METRICS["rate_limit_rejections"] += 1
        raise

    agent = _get_agent()
    if agent.audit.get_daily_tokens_used(principal.tenant_id) >= _DAILY_TOKEN_BUDGET:
        _METRICS["budget_rejections"] += 1
        raise HTTPException(status_code=429, detail="Daily token budget exceeded for tenant.")

    if _inflight_by_tenant[principal.tenant_id] >= _MAX_INFLIGHT_PER_TENANT:
        _METRICS["concurrency_rejections"] += 1
        raise HTTPException(status_code=429, detail="Too many concurrent queries for tenant.")

    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

    async def on_progress(ev: dict[str, Any]) -> None:
        await queue.put({"event": "progress", "data": json.dumps(ev)})

    async def worker() -> None:
        _inflight_by_tenant[principal.tenant_id] += 1
        t0 = time.monotonic()
        try:
            res = await agent.ask(principal.tenant_id, req.question, on_progress=on_progress)
            status = res.get("status", "unknown")
            _METRICS[f"queries_{status}_{principal.tenant_id}"] += 1
            if status in ("blocked", "invalid_sql"):
                _METRICS["blocked_total"] += 1
            logger.info(
                json.dumps(
                    {
                        "query_id": res.get("query_id"),
                        "tenant_id": principal.tenant_id,
                        "status": status,
                        "latency_ms": round((time.monotonic() - t0) * 1000.0, 2),
                    }
                )
            )
            await queue.put(
                {
                    "event": "complete",
                    "data": json.dumps(
                        {
                            "query_id": res["query_id"],
                            "status": res["status"],
                            "guardrail_reason": res["guardrail_reason"],
                            "generated_sql": res["generated_sql"],
                            "safe_sql": res["safe_sql"],
                            "rows": res["rows"],
                            "answer": res["answer"],
                        }
                    ),
                }
            )
        except asyncio.CancelledError:
            _METRICS["cancelled_on_disconnect"] += 1
            raise
        except Exception:
            err_id = uuid.uuid4().hex[:8]
            _METRICS["worker_errors"] += 1
            logger.exception("Worker error ref=%s tenant=%s", err_id, principal.tenant_id)
            await queue.put(
                {"event": "error", "data": json.dumps({"error": f"Internal error. Reference: {err_id}"})}
            )
        finally:
            _inflight_by_tenant[principal.tenant_id] = max(0, _inflight_by_tenant[principal.tenant_id] - 1)
            await queue.put(None)

    task = asyncio.create_task(worker())
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)

    async def gen():
        while True:
            if await request.is_disconnected():
                task.cancel()
                break
            try:
                item = await asyncio.wait_for(queue.get(), timeout=0.5)
            except asyncio.TimeoutError:
                continue
            if item is None:
                break
            yield item

    return EventSourceResponse(gen())
