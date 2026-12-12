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
    "groq": ("https://api.groq.com/openai/v1", "openai/gpt-oss-120b"),
    "openai": ("https://api.openai.com/v1", "gpt-4o-mini"),
}

# Some models emit typographic look-alikes (non-breaking hyphen, narrow/no-break spaces) that break identifier and
# citation matching; map them to their ASCII equivalents.
_ASCII = str.maketrans({"\u2011": "-", "\u202f": " ", "\u00a0": " ", "\u2060": None, "\u200b": None})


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
        if self.provider == "groq" and self.model.startswith("openai/gpt-oss"):
            # Reasoning tokens count against max_tokens; keep them small so the answer is not truncated.
            payload["reasoning_effort"] = "low"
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
        if resp.status_code == 413:
            return UpstreamError(
                "The request is larger than this LLM provider/model accepts (often a per-minute token cap on a free tier)"
                f"{': ' + detail[:200] if detail else ''}. Lower CONTEXT_MAX_CHARS or LLM_MAX_OUTPUT_TOKENS."
            )
        if resp.status_code == 429:
            return UpstreamError(
                "The LLM provider rate-limited the request"
                + (f": {detail[:240]}" if detail else ". Try again shortly.")
            )
        return UpstreamError(f"LLM provider error (HTTP {resp.status_code}){': ' + detail[:200] if detail else ''}")

    @staticmethod
    def _backoff(attempt: int, resp: httpx.Response | None) -> float:
        """Exponential backoff, but honour a provider's Retry-After (e.g. Groq per-minute token caps), capped at 30s."""
        try:
            wait = float(resp.headers["retry-after"]) if resp is not None else 0.0
        except (KeyError, ValueError):
            wait = 0.0
        return min(max(wait + 0.5 if wait else 0.0, 2**attempt), 30.0)

    async def complete(self, messages, *, json_mode=False, max_tokens=None, temperature=None) -> LLMResponse:
        payload = self._payload(
            messages, json_mode=json_mode, max_tokens=max_tokens, temperature=temperature, stream=False
        )
        last: Exception | None = None
        for attempt in range(self._s.llm_max_retries + 1):
            r: httpx.Response | None = None
            try:
                r = await self._client.post("/chat/completions", json=payload)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last = UpstreamError(f"Could not reach the LLM provider ({type(exc).__name__})")
            else:
                if r.status_code == 200:
                    data = r.json()
                    return LLMResponse(
                        text=(data["choices"][0]["message"]["content"] or "").translate(_ASCII),
                        model=data.get("model", self.model),
                        provider=self.provider,
                        usage=data.get("usage", {}),
                    )
                last = self._error(r)
                if r.status_code not in (429, 500, 502, 503, 504):
                    raise last
            if attempt < self._s.llm_max_retries:
                await asyncio.sleep(self._backoff(attempt, r))
        assert last is not None
        raise last

    async def stream(self, messages, *, max_tokens=None, temperature=None) -> AsyncIterator[str]:
        payload = self._payload(messages, json_mode=False, max_tokens=max_tokens, temperature=temperature, stream=True)
        for attempt in range(self._s.llm_max_retries + 1):
            started = False  # once a token has been yielded the stream is no longer retryable
            try:
                async with self._client.stream("POST", "/chat/completions", json=payload) as r:
                    if r.status_code != 200:
                        await r.aread()
                        err = self._error(r)
                        if r.status_code in (429, 500, 502, 503, 504) and attempt < self._s.llm_max_retries:
                            await asyncio.sleep(self._backoff(attempt, r))
                            continue
                        raise err
                    async for line in r.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            return
                        try:
                            delta = json.loads(data)["choices"][0]["delta"].get("content")
                        except (ValueError, KeyError, IndexError):
                            logger.warning("Skipping malformed LLM stream chunk")
                            continue
                        if delta:
                            started = True
                            yield delta.translate(_ASCII)
                    return
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if started or attempt >= self._s.llm_max_retries:
                    raise UpstreamError(f"LLM stream interrupted ({type(exc).__name__})") from exc
                await asyncio.sleep(self._backoff(attempt, None))
