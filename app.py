"""FastAPI + SSE backend for YourIT Real-Time Multi-Tenant Database Agent."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Any, Deque, Dict

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from src.audit_db import DBAuditLog
from src.config import BASE_DIR, settings
from src.db_graph import RealtimeDBAgent, invalidate_query_cache
from src.db_setup import init_enterprise_db
from src.governance import TENANT_POLICIES, get_live_scoped_schema, invalidate_schema_cache

init_enterprise_db()

_agent: RealtimeDBAgent | None = None
_RATE_WINDOW_SEC = 60.0
_RATE_MAX_REQ = 20
_ip_hits: Dict[str, Deque[float]] = defaultdict(deque)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global _agent
    _agent = RealtimeDBAgent()
    try:
        yield
    finally:
        if _agent is not None:
            await _agent.close()


app = FastAPI(title="YourIT Real-Time Multi-Tenant DB Agent", version="1.1.0", lifespan=lifespan)


def _get_agent() -> RealtimeDBAgent:
    global _agent
    if _agent is None:
        _agent = RealtimeDBAgent()
    return _agent


def _check_rate_limit(client_ip: str) -> None:
    now = time.monotonic()
    q = _ip_hits[client_ip]
    while q and (now - q[0]) > _RATE_WINDOW_SEC:
        q.popleft()
    if len(q) >= _RATE_MAX_REQ:
        raise HTTPException(status_code=429, detail="Rate limit exceeded (max 20 queries/minute).")
    q.append(now)


class ChatRequest(BaseModel):
    tenant_id: str
    question: str = Field(..., min_length=1, max_length=500)


class MutateRequest(BaseModel):
    action: str


class TTSRequest(BaseModel):
    text: str


@app.get("/")
async def home() -> FileResponse:
    return FileResponse(BASE_DIR / "static" / "index.html")


@app.get("/api/tenants")
async def list_tenants() -> JSONResponse:
    items = []
    for tid, p in TENANT_POLICIES.items():
        items.append(
            {
                "tenant_id": tid,
                "display_name": p.display_name,
                "description": p.description,
                "live_schema": get_live_scoped_schema(tid),
                "blocked_tables": sorted(p.blocked_tables),
                "blocked_columns": sorted(p.blocked_columns),
                "forced_filters": p.forced_filters,
            }
        )
    return JSONResponse({"tenants": items})


@app.get("/api/audits")
async def list_audits() -> JSONResponse:
    return JSONResponse({"audits": _get_agent().audit.list_audits(limit=30)})


@app.post("/api/demo/mutate")
async def demo_mutate(req: MutateRequest) -> JSONResponse:
    """Live DB mutator to demonstrate real-time updates & schema drift handling."""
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


@app.post("/api/tts")
async def text_to_speech(req: TTSRequest) -> Response:
    """Server-side neural TTS via edge-tts (AgentBharat pattern)."""
    import edge_tts

    communicate = edge_tts.Communicate(req.text[:800], voice="en-IN-NeerjaNeural")
    audio_bytes = bytearray()
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            audio_bytes.extend(chunk["data"])
    return Response(content=bytes(audio_bytes), media_type="audio/mpeg")


@app.post("/api/chat/stream")
async def chat_stream(req: ChatRequest, request: Request) -> EventSourceResponse:
    if req.tenant_id not in TENANT_POLICIES:
        raise HTTPException(status_code=400, detail="Invalid tenant_id")
    client_ip = request.client.host if request.client else "unknown"
    _check_rate_limit(client_ip)

    queue: asyncio.Queue[Dict[str, Any] | None] = asyncio.Queue()

    async def on_progress(ev: Dict[str, Any]) -> None:
        await queue.put({"event": "progress", "data": json.dumps(ev)})

    async def worker() -> None:
        try:
            agent = _get_agent()
            res = await agent.ask(req.tenant_id, req.question, on_progress=on_progress)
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
        except Exception as exc:
            await queue.put({"event": "error", "data": json.dumps({"error": str(exc)})})
        finally:
            await queue.put(None)

    asyncio.create_task(worker())

    async def gen():
        while True:
            item = await queue.get()
            if item is None:
                break
            yield item

    return EventSourceResponse(gen())
