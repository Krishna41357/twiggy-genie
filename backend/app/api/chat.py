"""Genie over HTTP. Replies and order tracking stream as server-sent events."""

import asyncio
import json
import time
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import CurrentUser, Session, limit_chat
from app.db import session_scope
from app.enums import ErrorCode
from app.errors import TwiggyError
from app.models import ChatThread, User
from app.services import accounts, orders, usuals
from app.services.lifecycle import FINISHED

router = APIRouter(prefix="/api", tags=["genie"])

HEARTBEAT_SECONDS = 8  # the app reconnects after 20 silent seconds


class ChatInput(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    thread_id: str | None = Field(None, description="Leave out to start a conversation")


class ThreadOut(BaseModel):
    id: str
    title: str
    created_at: datetime


def event_stream(events: AsyncIterator[dict[str, Any]]) -> StreamingResponse:
    async def lines() -> AsyncIterator[str]:
        async for event in events:
            yield f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"

    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    return StreamingResponse(lines(), media_type="text/event-stream", headers=headers)


async def _own_thread(session: Session, user: User, thread_id: str) -> ChatThread:
    thread = await session.get(ChatThread, thread_id)
    if thread is None or thread.user_id != user.id:
        raise TwiggyError(ErrorCode.NOT_FOUND, "You have no such conversation")
    return thread


@router.post("/chat", dependencies=[Depends(limit_chat)])
async def chat(
    body: ChatInput,
    request: Request,
    user: CurrentUser,
    session: Session,
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())],
) -> StreamingResponse:
    """Send a message. Events: thread, token, message, tool_start, tool_end, cart, error, done."""
    if body.thread_id:
        thread = await _own_thread(session, user, body.thread_id)
    else:
        thread = ChatThread(user_id=user.id, title=body.message[:80])
        session.add(thread)
        await session.flush()
    turn = request.app.state.genie.reply(
        thread_id=thread.id,
        token=credentials.credentials,
        text=body.message,
        profile=accounts.profile_out(user.profile),
        history=await orders.list_orders(session, user, limit=3),
        usuals=await usuals.list_usuals(session, user),
    )
    first = {"type": "thread", "id": thread.id, "title": thread.title}

    async def events() -> AsyncIterator[dict[str, Any]]:
        yield first
        try:
            async for event in turn:
                yield event
        except TwiggyError as error:
            yield {"type": "error", "text": error.message}

    return event_stream(events())


@router.get("/chat/threads")
async def threads(user: CurrentUser, session: Session) -> list[ThreadOut]:
    rows = await session.scalars(
        select(ChatThread)
        .where(ChatThread.user_id == user.id)
        .order_by(ChatThread.created_at.desc())
        .limit(30)
    )
    return [ThreadOut.model_validate(row, from_attributes=True) for row in rows]


@router.get("/chat/threads/{thread_id}")
async def transcript(
    thread_id: str, request: Request, user: CurrentUser, session: Session
) -> dict[str, Any]:
    await _own_thread(session, user, thread_id)
    return await request.app.state.genie.transcript(thread_id)


@router.get("/orders/{order_id}/events", tags=["commerce"])
async def order_events(order_id: str, user: CurrentUser, session: Session) -> StreamingResponse:
    """Push the order each time its status changes, until it is delivered or cancelled.

    It is also sent every few seconds without a change. A connection can die without either side
    being told, for example during a deploy, so silence tells the app to reconnect.
    """
    await orders.track_order(session, user, order_id)  # 404 before the stream starts

    async def events() -> AsyncIterator[dict[str, Any]]:
        last, sent = None, 0.0
        while last not in FINISHED:
            async with session_scope() as own:
                order = await orders.track_order(own, user, order_id)
            if order.status != last or time.monotonic() - sent >= HEARTBEAT_SECONDS:
                last, sent = order.status, time.monotonic()
                yield {"type": "order", "order": order.model_dump(mode="json")}
            if last not in FINISHED:
                await asyncio.sleep(2)

    return event_stream(events())
