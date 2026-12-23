"""Multi-LLM router with circuit breakers and token/speed/cost telemetry."""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any, Optional, TypeVar

import httpx
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_groq import ChatGroq
from pydantic import BaseModel

from src.config import settings

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)
TelemetryHook = Optional[Callable[[dict[str, Any]], Awaitable[None]]]

_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gemini:gemini-2.5-flash": (0.30, 2.50),
    "groq:openai/gpt-oss-120b": (0.33, 0.71),
    "groq:openai/gpt-oss-20b": (0.17, 0.36),
    "gemini": (0.30, 2.50),
    "groq": (0.33, 0.71),
    "local": (0.0, 0.0),
}


class _LocalOpenAICompatLLM:
    """Offline OpenAI-compatible HTTP client (Ollama / LM Studio / vLLM) for zero-internet PHI deployments."""

    def __init__(self, base_url: str, model: str, timeout_s: float = 60.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_s = timeout_s

    def with_structured_output(self, schema: type[T], include_raw: bool = True):
        raise NotImplementedError("Use JSON fallback for local OpenAI-compatible endpoint.")

    async def ainvoke(self, messages: list[Any]) -> AIMessage:
        payload_msgs = []
        for m in messages:
            role = "system" if isinstance(m, SystemMessage) else "user"
            payload_msgs.append({"role": role, "content": str(m.content)})
        async with httpx.AsyncClient(timeout=self.timeout_s) as client:
            resp = await client.post(
                f"{self.base_url}/chat/completions",
                json={
                    "model": self.model,
                    "messages": payload_msgs,
                    "temperature": 0.0,
                    "max_tokens": 220,
                    "keep_alive": "30m",
                },
            )
            resp.raise_for_status()
            data = resp.json()
        content = data["choices"][0]["message"]["content"]
        usage = data.get("usage") or {}
        return AIMessage(
            content=content,
            usage_metadata={
                "input_tokens": int(usage.get("prompt_tokens") or 0),
                "output_tokens": int(usage.get("completion_tokens") or 0),
                "total_tokens": int(usage.get("total_tokens") or 0),
            },
        )


def _estimate_cost(provider_name: str, in_tok: int, out_tok: int) -> float:
    family = (
        "local"
        if provider_name.startswith("local")
        else ("gemini" if provider_name.startswith("gemini") else "groq")
    )
    in_rate, out_rate = _PRICING_PER_1M.get(provider_name) or _PRICING_PER_1M.get(family, (0.33, 0.71))
    return (in_tok * in_rate + out_tok * out_rate) / 1_000_000.0


def _extract_tokens(msg: Any, prompt_chars: int, out_chars: int) -> tuple[int, int]:
    usage = getattr(msg, "usage_metadata", None) or {}
    if usage:
        in_t = int(usage.get("input_tokens") or 0)
        out_t = int(usage.get("output_tokens") or 0)
        if in_t or out_t:
            return in_t, out_t
    meta = getattr(msg, "response_metadata", None) or {}
    tok = meta.get("token_usage") or meta.get("usage") or {}
    if tok:
        in_t = int(tok.get("prompt_tokens") or tok.get("input_tokens") or 0)
        out_t = int(tok.get("completion_tokens") or tok.get("output_tokens") or 0)
        if in_t or out_t:
            return in_t, out_t
    return max(1, prompt_chars // 4), max(1, out_chars // 4)


class MultiLLMRouter:
    """Routes LLM calls across Gemini and Groq with circuit breakers and telemetry."""

    def __init__(self, on_telemetry: TelemetryHook = None) -> None:
        self.on_telemetry = on_telemetry
        self._local = (
            _LocalOpenAICompatLLM(settings.local_llm_base_url, settings.local_llm_model, timeout_s=180.0)
            if settings.local_llm_enabled
            else None
        )
        self._gemini = (
            ChatGoogleGenerativeAI(
                model=settings.gemini_model,
                google_api_key=settings.gemini_api_key,
                temperature=0.0,
            )
            if settings.gemini_api_key
            else None
        )
        self._groq_models = []
        if settings.groq_api_key:
            seen = set()
            for model_id in (settings.groq_model, *settings.groq_fallback_models):
                if model_id and model_id not in seen:
                    seen.add(model_id)
                    self._groq_models.append(
                        (
                            f"groq:{model_id}",
                            ChatGroq(
                                model=model_id,
                                groq_api_key=settings.groq_api_key,
                                temperature=0.0,
                            ),
                        )
                    )
        self._cooldown_until: dict[str, float] = {}

    def _providers(self):
        if settings.local_llm_enabled:
            local_llm = self._local or _LocalOpenAICompatLLM(
                settings.local_llm_base_url, settings.local_llm_model, timeout_s=120.0
            )
            return [(f"local:{settings.local_llm_model}", local_llm)]
        now = time.monotonic()
        providers = []
        if self._gemini is not None:
            providers.append((f"gemini:{settings.gemini_model}", self._gemini))
        providers.extend(self._groq_models)
        if not providers:
            raise RuntimeError("Set GEMINI_API_KEY and/or GROQ_API_KEY or LOCAL_LLM_ENABLED=true in .env.")
        healthy = [p for p in providers if self._cooldown_until.get(p[0], 0.0) <= now]
        return healthy if healthy else providers

    def _trip(self, name: str, exc: Exception) -> None:
        msg = str(exc)
        if any(c in msg for c in ("429", "503", "RESOURCE_EXHAUSTED", "UNAVAILABLE")):
            self._cooldown_until[name] = time.monotonic() + 45.0
        elif any(c in msg for c in ("401", "403", "404", "model_not_found")):
            self._cooldown_until[name] = time.monotonic() + 3600.0

    @staticmethod
    def _extract_json(text: str) -> str:
        text = text.strip()
        fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
        return fenced.group(1).strip() if fenced else text

    async def _record(
        self, stage: str, provider_name: str, duration_ms: float, in_tok: int, out_tok: int
    ) -> None:
        if self.on_telemetry is None:
            return
        tps = (out_tok / (duration_ms / 1000.0)) if duration_ms > 0 else 0.0
        cost = _estimate_cost(provider_name, in_tok, out_tok)
        provider, _, model = provider_name.partition(":")
        await self.on_telemetry(
            {
                "stage": stage,
                "provider": provider,
                "model": model,
                "duration_ms": round(duration_ms, 2),
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "tokens_per_sec": round(tps, 1),
                "estimated_cost_usd": round(cost, 6),
            }
        )

    async def ainvoke_structured(
        self, system_prompt: str, user_prompt: str, schema: type[T], stage: str = "llm"
    ) -> T:
        last_err: Exception | None = None
        prompt_chars = len(system_prompt) + len(user_prompt)
        messages = [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
        fields_hint = ", ".join(f'"{k}"' for k in schema.model_fields)
        for name, llm in self._providers():
            if not isinstance(llm, _LocalOpenAICompatLLM):
                t0 = time.perf_counter()
                try:
                    structured = llm.with_structured_output(schema, include_raw=True)
                    bundle = await structured.ainvoke(messages)
                    dt_ms = (time.perf_counter() - t0) * 1000.0
                    raw_msg = bundle.get("raw") if isinstance(bundle, dict) else None
                    parsed = bundle.get("parsed") if isinstance(bundle, dict) else bundle
                    if parsed is None:
                        raise ValueError("Structured output returned None")
                    out_obj = parsed if isinstance(parsed, schema) else schema.model_validate(parsed)
                    in_t, out_t = _extract_tokens(raw_msg, prompt_chars, len(out_obj.model_dump_json()))
                    await self._record(stage, name, dt_ms, in_t, out_t)
                    return out_obj
                except Exception as exc:
                    logger.warning("Structured call failed on %s: %s; trying JSON fallback", name, exc)
            t1 = time.perf_counter()
            try:
                raw_msg = await llm.ainvoke(
                    [
                        SystemMessage(
                            content=(
                                f"{system_prompt}\n\n"
                                f"Return ONLY a valid JSON object with keys ({fields_hint}), no markdown and no schema."
                            )
                        ),
                        HumanMessage(content=user_prompt),
                    ]
                )
                dt_ms = (time.perf_counter() - t1) * 1000.0
                content = raw_msg.content if isinstance(raw_msg.content, str) else str(raw_msg.content)
                out_obj = schema.model_validate_json(self._extract_json(content))
                in_t, out_t = _extract_tokens(raw_msg, prompt_chars, len(content))
                await self._record(stage, name, dt_ms, in_t, out_t)
                return out_obj
            except Exception as json_exc:
                self._trip(name, json_exc)
                last_err = json_exc
        raise RuntimeError(f"All LLM providers failed for {schema.__name__}: {last_err}")

    async def ainvoke_text(self, system_prompt: str, user_prompt: str, stage: str = "answer") -> str:
        last_err: Exception | None = None
        prompt_chars = len(system_prompt) + len(user_prompt)
        messages = [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
        for name, llm in self._providers():
            t0 = time.perf_counter()
            try:
                msg = await llm.ainvoke(messages)
                dt_ms = (time.perf_counter() - t0) * 1000.0
                if isinstance(msg.content, list):
                    text = "".join(
                        p.get("text", "") if isinstance(p, dict) else str(p) for p in msg.content
                    ).strip()
                else:
                    text = (msg.content if isinstance(msg.content, str) else str(msg.content)).strip()
                in_t, out_t = _extract_tokens(msg, prompt_chars, len(text))
                await self._record(stage, name, dt_ms, in_t, out_t)
                return text
            except Exception as exc:
                self._trip(name, exc)
                last_err = exc
        raise RuntimeError(f"All LLM providers failed: {last_err}")
