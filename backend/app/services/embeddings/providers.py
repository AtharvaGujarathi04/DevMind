"""Embedding providers behind one interface.

* local-hash     – deterministic feature-hashing of identifier sub-tokens. Offline, no model download,
                   genuinely vectorised (so pgvector search runs for real) but LEXICAL, not semantic.
                   Intended for development, tests and evaluation baselines. Labelled as such in the UI/API.
* openai         – any OpenAI-compatible /embeddings endpoint (OpenAI, Azure-compatible gateways, local servers).
* sentence-transformers – optional local model (`pip install sentence-transformers`).
"""

import asyncio
import hashlib
import logging
import math
from abc import ABC, abstractmethod
from collections import Counter

import httpx

from app.core.config import Settings, get_settings
from app.core.errors import ServiceUnavailableError, UpstreamError
from app.services.parsing.text import STOPWORDS, compound_identifiers, subtokens

logger = logging.getLogger(__name__)


class EmbeddingProvider(ABC):
    name: str
    model: str
    dimensions: int
    semantic: bool = True

    @abstractmethod
    async def embed(self, texts: list[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]:
        return (await self.embed([text]))[0]

    def describe(self) -> dict:
        return {"provider": self.name, "model": self.model, "dimensions": self.dimensions, "semantic": self.semantic}


class HashingEmbeddingProvider(EmbeddingProvider):
    name = "local-hash"
    semantic = False

    def __init__(self, model: str, dimensions: int):
        self.model, self.dimensions = model, dimensions

    @staticmethod
    def _bucket(token: str, dim: int) -> tuple[int, float]:
        h = hashlib.blake2b(token.encode(), digest_size=8).digest()
        n = int.from_bytes(h, "big")
        return n % dim, 1.0 if (n >> 63) & 1 else -1.0

    def _vector(self, text: str) -> list[float]:
        feats: Counter[str] = Counter()
        words = subtokens(text)
        feats.update(words)
        feats.update(
            {w: 1 for w in compound_identifiers(text) if w not in STOPWORDS}
        )  # whole identifiers (getUserById)
        feats.update(f"{a}_{b}" for a, b in zip(words, words[1:], strict=False))  # bigrams capture phrases
        vec = [0.0] * self.dimensions
        for tok, tf in feats.items():
            idx, sign = self._bucket(tok, self.dimensions)
            weight = 1.0 + math.log(tf)
            if "_" in tok:
                weight *= 0.6
            vec[idx] += sign * weight
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return await asyncio.to_thread(lambda: [self._vector(t) for t in texts])


class OpenAIEmbeddingProvider(EmbeddingProvider):
    name = "openai"

    def __init__(self, s: Settings):
        if not s.embedding_api_key:
            raise ServiceUnavailableError("EMBEDDING_API_KEY is required for the openai embedding provider")
        self.model, self.dimensions = s.embedding_model, s.embedding_dimensions
        self._s = s
        self._client = httpx.AsyncClient(
            base_url=s.embedding_base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {s.embedding_api_key}"},
            timeout=httpx.Timeout(60.0),
        )

    async def embed(self, texts: list[str]) -> list[list[float]]:
        payload: dict = {"model": self.model, "input": texts}
        if self.model.startswith("text-embedding-3"):
            payload["dimensions"] = self.dimensions
        last: Exception | None = None
        for attempt in range(self._s.embedding_max_retries + 1):
            try:
                r = await self._client.post("/embeddings", json=payload)
                if r.status_code == 429 or r.status_code >= 500:
                    last = UpstreamError(f"Embedding provider returned HTTP {r.status_code}")
                elif r.status_code >= 400:
                    raise UpstreamError(f"Embedding provider rejected the request (HTTP {r.status_code})")
                else:
                    data = sorted(r.json()["data"], key=lambda d: d["index"])
                    return [d["embedding"] for d in data]
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last = exc
            await asyncio.sleep(min(2**attempt, 10))
        raise UpstreamError(f"Embedding provider unavailable after retries: {last}")


class SentenceTransformerProvider(EmbeddingProvider):
    name = "sentence-transformers"

    def __init__(self, s: Settings):
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise ServiceUnavailableError("Install `sentence-transformers` to use this embedding provider") from exc
        self._model = SentenceTransformer(s.embedding_model)
        self.model = s.embedding_model
        get_dim = getattr(self._model, "get_embedding_dimension", None) or self._model.get_sentence_embedding_dimension
        self.dimensions = int(get_dim() or s.embedding_dimensions)

    async def embed(self, texts: list[str]) -> list[list[float]]:
        vecs = await asyncio.to_thread(lambda: self._model.encode(texts, normalize_embeddings=True).tolist())
        return vecs


_provider: EmbeddingProvider | None = None


def get_embedding_provider() -> EmbeddingProvider:
    global _provider
    if _provider is None:
        s = get_settings()
        if s.embedding_provider == "openai":
            _provider = OpenAIEmbeddingProvider(s)
        elif s.embedding_provider == "sentence-transformers":
            _provider = SentenceTransformerProvider(s)
        else:
            _provider = HashingEmbeddingProvider(s.embedding_model, s.embedding_dimensions)
        if _provider.dimensions != s.embedding_dimensions:
            raise ServiceUnavailableError(
                f"Embedding model '{_provider.model}' produces {_provider.dimensions}-d vectors but EMBEDDING_DIMENSIONS="
                f"{s.embedding_dimensions}. The database column and this setting must match (see docs/database-design.md)."
            )
    return _provider


def reset_embedding_provider() -> None:
    global _provider
    _provider = None


async def embed_in_batches(
    provider: EmbeddingProvider, texts: list[str], batch_size: int, on_batch=None
) -> list[list[float]]:
    out: list[list[float]] = []
    for i in range(0, len(texts), batch_size):
        batch = texts[i : i + batch_size]
        vecs = await provider.embed(batch)
        if len(vecs) != len(batch) or any(len(v) != provider.dimensions for v in vecs):
            raise UpstreamError("Embedding provider returned vectors with unexpected count/dimension")
        out.extend(vecs)
        if on_batch:
            await on_batch(len(out))
    return out
