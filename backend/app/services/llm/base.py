from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class LLMResponse:
    text: str
    model: str
    provider: str
    usage: dict[str, Any] = field(default_factory=dict)


class LLMClient(Protocol):
    provider: str
    model: str

    async def complete(
        self,
        messages: list[dict[str, str]],
        *,
        json_mode: bool = False,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> LLMResponse: ...

    def stream(
        self, messages: list[dict[str, str]], *, max_tokens: int | None = None, temperature: float | None = None
    ) -> AsyncIterator[str]: ...

    async def aclose(self) -> None: ...


@dataclass
class LLMHandle:
    """Resolved LLM configuration for a request. `client is None` means local/extractive development mode."""

    client: LLMClient | None
    provider: str
    model: str | None
    source: str  # user | server | none

    @property
    def configured(self) -> bool:
        return self.client is not None

    def describe(self) -> dict[str, Any]:
        return {
            "provider": self.provider if self.client else "local",
            "model": self.model if self.client else None,
            "configured": self.configured,
            "source": self.source,
        }
