"""Chat-completions client for OpenAI-compatible APIs (Groq, OpenAI, vLLM, LM Studio...)."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator

import httpx

from app.core.config import get_settings
from app.core.errors import UpstreamError
from app.services.llm.base import LLMResponse

logger = logging.getLogger(__name__)

DEFAULTS = {
    "groq": ("https://api.groq.com/openai/v1", "llama-3.3-70b-versatile"),
    "openai": ("https://api.openai.com/v1", "gpt-4o-mini"),
}


class OpenAICompatClient:
    def __init__(self, provider: str, api_key: str, model: str | None = None, base_url: str | None = None):
        s = get_settings()
        default_url, default_model = DEFAULTS.get(provider, DEFAULTS["openai"])
        self.provider = provider
        self.model = model or default_model
        self._s = s
        self._client = httpx.AsyncClient(
            base_url=(base_url or default_url).rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            timeout=httpx.Timeout(s.llm_timeout_seconds, connect=10.0),
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    def _payload(self, messages, *, json_mode: bool, max_tokens, temperature, stream: bool) -> dict:
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": self._s.llm_temperature if temperature is None else temperature,
            "max_tokens": max_tokens or self._s.llm_max_output_tokens,
            "stream": stream,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        return payload

    @staticmethod
    def _error(resp: httpx.Response) -> UpstreamError:
        detail = ""
        try:
            detail = resp.json().get("error", {}).get("message", "")
        except ValueError:
            pass
        if resp.status_code in (401, 403):
            return UpstreamError("The LLM provider rejected the API key. Check it in Settings.")
        if resp.status_code == 429:
            return UpstreamError("The LLM provider rate-limited the request. Try again shortly.")
        return UpstreamError(f"LLM provider error (HTTP {resp.status_code}){': ' + detail[:200] if detail else ''}")

    async def complete(self, messages, *, json_mode=False, max_tokens=None, temperature=None) -> LLMResponse:
        payload = self._payload(
            messages, json_mode=json_mode, max_tokens=max_tokens, temperature=temperature, stream=False
        )
        last: Exception | None = None
        for attempt in range(self._s.llm_max_retries + 1):
            try:
                r = await self._client.post("/chat/completions", json=payload)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last = UpstreamError(f"Could not reach the LLM provider ({type(exc).__name__})")
            else:
                if r.status_code == 200:
                    data = r.json()
                    return LLMResponse(
                        text=data["choices"][0]["message"]["content"] or "",
                        model=data.get("model", self.model),
                        provider=self.provider,
                        usage=data.get("usage", {}),
                    )
                last = self._error(r)
                if r.status_code not in (429, 500, 502, 503, 504):
                    raise last
            if attempt < self._s.llm_max_retries:
                await asyncio.sleep(min(2**attempt, 8))
        assert last is not None
        raise last

    async def stream(self, messages, *, max_tokens=None, temperature=None) -> AsyncIterator[str]:
        payload = self._payload(messages, json_mode=False, max_tokens=max_tokens, temperature=temperature, stream=True)
        try:
            async with self._client.stream("POST", "/chat/completions", json=payload) as r:
                if r.status_code != 200:
                    await r.aread()
                    raise self._error(r)
                async for line in r.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        return
                    try:
                        delta = json.loads(data)["choices"][0]["delta"].get("content")
                    except (ValueError, KeyError, IndexError):
                        continue
                    if delta:
                        yield delta
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise UpstreamError(f"LLM stream interrupted ({type(exc).__name__})") from exc
