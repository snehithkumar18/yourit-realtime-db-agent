"""Test offline local OpenAI-compatible LLM routing (Ollama / LM Studio) with zero external API calls."""

from __future__ import annotations

import asyncio
import json
import threading
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer

from pydantic import BaseModel

import src.llm_router as llm_mod
from src.config import settings


class _DummySQL(BaseModel):
    sql: str


def test_local_llm_offline_routing(monkeypatch) -> None:
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            calls.append(body)
            is_json = "Return ONLY a valid JSON object" in body["messages"][0]["content"]
            content = '{"sql": "SELECT COUNT(*) FROM osha_incidents"}' if is_json else "There are 4 incidents."
            resp = json.dumps(
                {
                    "choices": [{"message": {"content": content}}],
                    "usage": {"prompt_tokens": 120, "completion_tokens": 18, "total_tokens": 138},
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self.wfile.write(resp)

        def log_message(self, format, *args) -> None:  # noqa: A002
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        monkeypatch.setattr(
            llm_mod,
            "settings",
            replace(
                settings,
                local_llm_enabled=True,
                local_llm_base_url=f"http://127.0.0.1:{port}/v1",
                local_llm_model="llama3.1:8b",
            ),
        )
        events = []

        async def on_tel(ev):
            events.append(ev)

        router = llm_mod.MultiLLMRouter(on_telemetry=on_tel)
        sql_res = asyncio.run(router.ainvoke_structured("sys", "count incidents", _DummySQL, stage="generate_sql"))
        ans_res = asyncio.run(router.ainvoke_text("sys", "format rows", stage="grounded_answer"))

        assert sql_res.sql == "SELECT COUNT(*) FROM osha_incidents"
        assert ans_res == "There are 4 incidents."
        assert len(calls) == 2
        assert all(ev["provider"] == "local" and ev["estimated_cost_usd"] == 0.0 for ev in events)
        assert events[0]["input_tokens"] == 120 and events[0]["output_tokens"] == 18
    finally:
        server.shutdown()
        server.server_close()
