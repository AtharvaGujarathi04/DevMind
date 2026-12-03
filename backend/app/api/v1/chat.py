import logging
from collections.abc import AsyncIterator
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.api.deps import CurrentUser, SessionDep
from app.core.errors import AppError
from app.core.rate_limit import rate_limit
from app.models import Conversation, Message
from app.schemas.chat import ChatRequest, ChatResponse, ConversationDetail, ConversationOut, MessageOut
from app.services import chat as chat_service
from app.services.repositories import get_owned_repository

logger = logging.getLogger(__name__)
router = APIRouter(tags=["chat"])


@router.post(
    "/repositories/{repo_id}/chat",
    dependencies=[Depends(rate_limit("llm", "rate_limit_llm_per_minute"))],
    response_model=None,
)
async def chat(repo_id: UUID, body: ChatRequest, user: CurrentUser, session: SessionDep):
    """Ask a question about the repository. `stream=true` returns Server-Sent Events; otherwise JSON."""
    await get_owned_repository(session, user, repo_id)  # 404 for repositories the caller does not own
    if body.conversation_id:
        await chat_service.get_owned_conversation(session, user, body.conversation_id)

    if not body.stream:
        saved = None
        async for ev in chat_service.chat_events(user.id, repo_id, body.content, body.conversation_id, stream=False):
            if ev["type"] == "saved":
                saved = ev
        assert saved is not None
        return ChatResponse(
            conversation=ConversationOut.model_validate(saved["conversation"]),
            user_message=MessageOut.model_validate(saved["user_message"]),
            assistant_message=MessageOut.model_validate(saved["assistant_message"]),
        )

    async def event_stream() -> AsyncIterator[str]:
        try:
            async for ev in chat_service.chat_events(user.id, repo_id, body.content, body.conversation_id, stream=True):
                if ev["type"] == "saved":
                    continue
                yield chat_service.sse(ev["type"], ev)
        except AppError as exc:
            yield chat_service.sse("error", {"code": exc.code, "message": exc.message})
        except Exception:
            logger.exception("Chat stream failed")
            yield chat_service.sse(
                "error",
                {"code": "internal_error", "message": "An unexpected error occurred while generating the answer."},
            )
        yield chat_service.sse("done", {})

    return StreamingResponse(
        event_stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )


@router.get("/repositories/{repo_id}/conversations", response_model=list[ConversationOut])
async def list_repo_conversations(
    repo_id: UUID,
    user: CurrentUser,
    session: SessionDep,
    limit: int = Query(30, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    repo = await get_owned_repository(session, user, repo_id)
    q = (
        select(Conversation)
        .where(Conversation.repository_id == repo.id, Conversation.user_id == user.id)
        .order_by(Conversation.updated_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return list((await session.scalars(q)).all())


@router.get("/conversations/{conv_id}", response_model=ConversationDetail)
async def get_conversation(conv_id: UUID, user: CurrentUser, session: SessionDep) -> ConversationDetail:
    conv = await chat_service.get_owned_conversation(session, user, conv_id)
    msgs = (
        await session.scalars(select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at))
    ).all()
    return ConversationDetail(
        **ConversationOut.model_validate(conv).model_dump(), messages=[MessageOut.model_validate(m) for m in msgs]
    )


@router.delete("/conversations/{conv_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(conv_id: UUID, user: CurrentUser, session: SessionDep) -> Response:
    conv = await chat_service.get_owned_conversation(session, user, conv_id)
    await session.delete(conv)
    await session.commit()
    return Response(status_code=204)
