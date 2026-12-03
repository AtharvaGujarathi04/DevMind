import json
import logging
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ConflictError, NotFoundError
from app.db.session import get_sessionmaker
from app.models import Conversation, Message, Repository, User
from app.services.embeddings.providers import get_embedding_provider
from app.services.llm.resolve import resolve_llm
from app.services.rag.pipeline import HistoryTurn, run_rag

logger = logging.getLogger(__name__)


def sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


async def get_owned_conversation(session: AsyncSession, user: User, conv_id: UUID) -> Conversation:
    conv = await session.scalar(select(Conversation).where(Conversation.id == conv_id, Conversation.user_id == user.id))
    if conv is None:
        raise NotFoundError("Conversation not found")
    return conv


async def _history(session: AsyncSession, conv_id: UUID) -> list[HistoryTurn]:
    msgs = (
        await session.scalars(select(Message).where(Message.conversation_id == conv_id).order_by(Message.created_at))
    ).all()
    return [HistoryTurn(m.role, m.content, (m.meta or {}).get("cited_symbols")) for m in msgs]


async def chat_events(
    user_id: UUID, repo_id: UUID, content: str, conversation_id: UUID | None, stream: bool
) -> AsyncIterator[dict[str, Any]]:
    """Runs one chat turn in its own DB session (safe for streaming responses) and yields RAG events plus `saved`."""
    async with get_sessionmaker()() as session:
        user = await session.get(User, user_id)
        repo = await session.scalar(select(Repository).where(Repository.id == repo_id, Repository.owner_id == user_id))
        if user is None or repo is None:
            raise NotFoundError("Repository not found")
        if repo.status != "ready":
            raise ConflictError(f"Repository is {repo.status}. Chat is available once indexing has finished.")
        if conversation_id:
            conv = await get_owned_conversation(session, user, conversation_id)
            if conv.repository_id != repo.id:
                raise NotFoundError("Conversation not found")
        else:
            conv = Conversation(user_id=user.id, repository_id=repo.id, title=content.strip().replace("\n", " ")[:80])
            session.add(conv)
            await session.flush()
        history = await _history(session, conv.id)
        user_msg = Message(conversation_id=conv.id, role="user", content=content, sources=[], meta={})
        session.add(user_msg)
        await session.commit()

        llm = await resolve_llm(session, user)
        provider = get_embedding_provider()
        final: dict[str, Any] | None = None
        try:
            async for ev in run_rag(session, repo, content, history, llm, provider, stream=stream):
                if ev["type"] == "final":
                    final = ev
                else:
                    yield ev
        except AppError as exc:
            await _save_failure(session, conv, exc.message)
            raise
        finally:
            if llm.client is not None:
                await llm.client.aclose()
        assert final is not None
        cited_symbols = [c["symbol_name"] for c in final["citations"] if c.get("symbol_name")][:6]
        meta = {
            k: final[k]
            for k in (
                "warnings",
                "confidence",
                "evidence",
                "insufficient_evidence",
                "validation",
                "meta",
                "retrieved_sources",
            )
        } | {"cited_symbols": cited_symbols}
        assistant = Message(
            conversation_id=conv.id, role="assistant", content=final["answer"], sources=final["citations"], meta=meta
        )
        session.add(assistant)
        conv.title = conv.title or content[:80]
        await session.commit()
        await session.refresh(conv)
        await session.refresh(user_msg)
        await session.refresh(assistant)
        yield {
            "type": "final",
            **final,
            "conversation_id": str(conv.id),
            "message_id": str(assistant.id),
            "user_message_id": str(user_msg.id),
        }
        yield {"type": "saved", "conversation": conv, "user_message": user_msg, "assistant_message": assistant}


async def _save_failure(session: AsyncSession, conv: Conversation, message: str) -> None:
    session.add(
        Message(
            conversation_id=conv.id,
            role="assistant",
            content=f"Request failed: {message}",
            sources=[],
            meta={"error": message, "warnings": [message]},
        )
    )
    await session.commit()
