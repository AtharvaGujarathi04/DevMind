import json

import httpx
import pytest
import respx

from app.core.errors import UpstreamError
from app.services.llm import openai_compat
from app.services.llm.openai_compat import OpenAICompatClient

URL = "https://api.groq.com/openai/v1/chat/completions"
OK = {"model": "openai/gpt-oss-120b", "choices": [{"message": {"content": "hi"}}], "usage": {}}


@pytest.fixture
def sleeps(monkeypatch):
    calls: list[float] = []

    async def fake_sleep(s):
        calls.append(s)

    monkeypatch.setattr(openai_compat.asyncio, "sleep", fake_sleep)
    return calls


async def test_groq_default_model_and_low_reasoning_effort():
    client = OpenAICompatClient("groq", "k")
    assert client.model == "openai/gpt-oss-120b"
    with respx.mock:
        route = respx.post(URL).respond(json=OK)
        await client.complete([{"role": "user", "content": "x"}], json_mode=True)
        body = json.loads(route.calls[0].request.content)
    await client.aclose()
    assert body["reasoning_effort"] == "low" and body["response_format"] == {"type": "json_object"}


async def test_other_models_get_no_reasoning_effort():
    client = OpenAICompatClient("groq", "k", model="llama-3.1-8b-instant")
    with respx.mock:
        route = respx.post(URL).respond(json=OK)
        await client.complete([{"role": "user", "content": "x"}])
        assert "reasoning_effort" not in json.loads(route.calls[0].request.content)
    await client.aclose()


async def test_429_honours_retry_after_then_succeeds(sleeps):
    client = OpenAICompatClient("groq", "k")
    with respx.mock:
        respx.post(URL).mock(
            side_effect=[
                httpx.Response(429, headers={"retry-after": "9"}, json={"error": {"message": "TPM"}}),
                httpx.Response(200, json=OK),
            ]
        )
        res = await client.complete([{"role": "user", "content": "x"}])
    await client.aclose()
    assert res.text == "hi" and sleeps == [9.5]


async def test_429_error_carries_provider_reason(sleeps):
    client = OpenAICompatClient("groq", "k")
    with respx.mock:
        respx.post(URL).respond(429, json={"error": {"message": "Rate limit reached on tokens per minute (TPM)"}})
        with pytest.raises(UpstreamError, match="tokens per minute"):
            await client.complete([{"role": "user", "content": "x"}])
    await client.aclose()
    assert len(sleeps) == 2  # llm_max_retries=2 -> two waits, then the error is raised


async def test_413_tells_the_operator_what_to_lower():
    client = OpenAICompatClient("groq", "k")
    with respx.mock:
        respx.post(URL).respond(413, json={"error": {"message": "Request too large (TPM 8000)"}})
        with pytest.raises(UpstreamError, match="CONTEXT_MAX_CHARS"):
            await client.complete([{"role": "user", "content": "x"}])
    await client.aclose()


def _sse(*chunks):
    body = "".join(f'data: {{"choices":[{{"delta":{{"content":"{c}"}}}}]}}\n\n' for c in chunks) + "data: [DONE]\n\n"
    return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})


async def test_stream_retries_429_before_first_token(sleeps):
    client = OpenAICompatClient("groq", "k")
    with respx.mock:
        respx.post(URL).mock(
            side_effect=[
                httpx.Response(429, headers={"retry-after": "3"}, json={"error": {"message": "TPM"}}),
                _sse("a", "b"),
            ]
        )
        out = [t async for t in client.stream([{"role": "user", "content": "x"}])]
    await client.aclose()
    assert out == ["a", "b"] and sleeps == [3.5]


async def test_stream_gives_up_after_retries(sleeps):
    client = OpenAICompatClient("groq", "k")
    with respx.mock:
        respx.post(URL).respond(429, json={"error": {"message": "tokens per minute"}})
        with pytest.raises(UpstreamError, match="tokens per minute"):
            _ = [t async for t in client.stream([{"role": "user", "content": "x"}])]
    await client.aclose()
    assert len(sleeps) == 2


async def test_typographic_lookalikes_are_normalised_complete_and_stream():
    client = OpenAICompatClient("groq", "k")
    with respx.mock:
        respx.post(URL).mock(
            side_effect=[
                httpx.Response(200, json={"choices": [{"message": {"content": "sub‑app [S1]"}}], "usage": {}}),
                _sse("sub‑app", " [S1]"),
            ]
        )
        res = await client.complete([{"role": "user", "content": "x"}])
        out = "".join([t async for t in client.stream([{"role": "user", "content": "x"}])])
    await client.aclose()
    assert res.text == "sub-app [S1]" and out == "sub-app [S1]"
