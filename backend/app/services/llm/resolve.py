from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import ServiceUnavailableError
from app.core.security import decrypt_secret
from app.models import User, UserApiKey
from app.services.llm.base import LLMClient, LLMHandle
from app.services.llm.openai_compat import DEFAULTS, OpenAICompatClient

_override: LLMClient | None = None


def set_llm_override(client: LLMClient | None) -> None:
    """Inject a client (tests, evaluation harness). Production code never calls this."""
    global _override
    _override = client


async def resolve_llm(session: AsyncSession, user: User) -> LLMHandle:
    """Priority: test override > the user's own saved provider key > server environment key > local (no LLM)."""
    if _override is not None:
        return LLMHandle(_override, _override.provider, _override.model, "server")
    s = get_settings()
    if user.llm_provider in DEFAULTS:
        key = await session.scalar(
            select(UserApiKey).where(UserApiKey.user_id == user.id, UserApiKey.provider == user.llm_provider)
        )
        if key:
            try:
                api_key = decrypt_secret(key.encrypted_key)
            except ValueError as exc:  # SECRET_KEY was rotated after the key was stored
                raise ServiceUnavailableError(
                    "Your saved LLM API key can no longer be decrypted (the server SECRET_KEY changed). "
                    "Re-enter it in Settings."
                ) from exc
            client = OpenAICompatClient(user.llm_provider, api_key, user.llm_model)
            return LLMHandle(client, user.llm_provider, client.model, "user")
    if s.llm_provider != "local" and s.llm_api_key:
        client = OpenAICompatClient(s.llm_provider, s.llm_api_key, s.llm_model, s.llm_base_url)
        return LLMHandle(client, s.llm_provider, client.model, "server")
    return LLMHandle(None, "local", None, "none")
