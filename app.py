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
from typing import Any, Deque, Dict, Set

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from sse_starlette.sse import EventSourceResponse

from src.auth import Principal, require_principal, validate_auth_config
from src.config import BASE_DIR, settings, validate_runtime_config
from src.db_graph import RealtimeDBAgent, invalidate_query_cache
from src.db_setup import init_enterprise_db
from src.governance import get_policy, invalidate_schema_cache

logger = logging.getLogger(__name__)

validate_runtime_config()
if settings.active_backend == "sqlite":
    init_enterprise_db()
validate_auth_config()

_agent: RealtimeDBAgent | None = None
_background_tasks: Set[asyncio.Task[Any]] = set()
_RATE_WINDOW_SEC = 60.0
_RATE_MAX_REQ = 20
_principal_hits: Dict[str, Deque[float]] = defaultdict(deque)
_inflight_by_tenant: Dict[str, int] = defaultdict(int)
_MAX_INFLIGHT_PER_TENANT = 4
_DAILY_TOKEN_BUDGET = 200_000
_METRICS: Dict[str, int] = defaultdict(int)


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


@app.get("/")
async def home() -> FileResponse:
    return FileResponse(BASE_DIR / "static" / "index.html")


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

    queue: asyncio.Queue[Dict[str, Any] | None] = asyncio.Queue()

    async def on_progress(ev: Dict[str, Any]) -> None:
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
