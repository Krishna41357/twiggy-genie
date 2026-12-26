"""Runs one chat turn and yields events for the app."""

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.agent import model
from app.agent.graph import Context, build_graph
from app.agent.tools import connect
from app.config import get_settings
from app.enums import ErrorCode
from app.errors import TwiggyError
from app.schemas import OrderOut, ProfileOut, UsualOut

logger = logging.getLogger(__name__)


class Genie:
    def __init__(self, checkpointer: Any):
        self._graph = build_graph(checkpointer)
        self._busy: set[str] = set()
        self._tasks: set[asyncio.Task[None]] = set()

    async def reply(
        self,
        *,
        thread_id: str,
        token: str,
        text: str,
        profile: ProfileOut,
        history: list[OrderOut],
        usuals: list[UsualOut],
    ) -> AsyncIterator[dict[str, Any]]:
        """Run one turn in its own task, so it finishes and is saved even if the app disconnects."""
        if thread_id in self._busy:
            raise TwiggyError(ErrorCode.CHAT_BUSY, "Genie is still answering your last message")
        self._busy.add(thread_id)
        events: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

        async def work() -> None:
            try:
                await self._turn(
                    events.put_nowait, thread_id, token, text, profile, history, usuals
                )
            finally:
                self._busy.discard(thread_id)
                events.put_nowait(None)

        task = asyncio.create_task(work())
        self._tasks.add(task)  # asyncio keeps only weak references
        task.add_done_callback(self._tasks.discard)
        while (event := await events.get()) is not None:
            yield event

    async def _turn(
        self,
        emit: Callable[[dict[str, Any]], None],
        thread_id: str,
        token: str,
        text: str,
        profile: ProfileOut,
        history: list[OrderOut],
        usuals: list[UsualOut],
    ) -> None:
        started = time.perf_counter()
        usage = {"input_tokens": 0, "output_tokens": 0}
        tool_calls = 0
        try:
            llm = model.get_model()  # before connecting, or the client would wrap its error
            async with connect(token) as tools:
                context = Context(llm, tools, profile, history, usuals)
                async for event in self._graph.astream(
                    {"messages": [HumanMessage(text)], "profile_budget": profile.default_budget},
                    {"configurable": {"thread_id": thread_id}, "recursion_limit": 40},
                    context=context,
                    stream_mode="custom",
                ):
                    tool_calls = tools.calls_made
                    if event["type"] == "usage":
                        usage = {k: usage[k] + event[k] for k in usage}
                    else:
                        emit(event)
        except model.ModelNotConfigured:
            emit({"type": "error", "text": "Genie has no language model yet. Set LLM_API_KEY."})
        except Exception as error:
            logger.exception("Chat turn failed")
            reason = "Genie hit a problem and stopped."
            if model.out_of_credit(error):
                reason = "Genie's AI model has run out of credit. Your cart and orders still work."
            emit({"type": "error", "text": f"{reason} Check your orders, then try again."})
        settings = get_settings()
        cost = (
            usage["input_tokens"] * settings.llm_price_in
            + usage["output_tokens"] * settings.llm_price_out
        ) / 1_000_000
        ms = round((time.perf_counter() - started) * 1000)
        emit(
            {
                "type": "done",
                "ms": ms,
                "tool_calls": tool_calls,
                "model": settings.llm_model,
                **usage,
                "cost_usd": round(cost, 6),
            }
        )

    async def transcript(self, thread_id: str) -> dict[str, Any]:
        """A saved conversation, in the shape the app builds from live events."""
        state = await self._graph.aget_state({"configurable": {"thread_id": thread_id}})
        items: list[dict[str, Any]] = []
        tools: dict[str, dict[str, Any]] = {}
        for message in state.values.get("messages", []):
            if isinstance(message, HumanMessage):
                items.append({"type": "user", "text": message.text})
            elif isinstance(message, AIMessage):
                if message.text:
                    card = message.additional_kwargs.get("card")
                    items.append({"type": "genie", "text": message.text, "card": card})
                for call in message.tool_calls:
                    if call["name"] != "ask_user":
                        tools[call["id"]] = {
                            "type": "tool",
                            "id": call["id"],
                            "name": call["name"],
                            "arguments": call["args"],
                        }
                        items.append(tools[call["id"]])
            elif isinstance(message, ToolMessage) and message.tool_call_id in tools:
                step = tools[message.tool_call_id]
                if (message.artifact or {}).get("hidden"):
                    items.remove(step)  # it never ran
                else:
                    step.update(message.artifact or {"ok": False})
        return {"items": items, "awaiting_yes": bool(state.values.get("pending"))}


@asynccontextmanager
async def open_genie() -> AsyncIterator[Genie]:
    async with AsyncConnectionPool(
        get_settings().psycopg_url,
        min_size=1,
        max_size=5,
        check=AsyncConnectionPool.check_connection,  # Neon closes idle connections
        kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": dict_row},
        open=False,
    ) as pool:
        checkpointer = AsyncPostgresSaver(pool)
        await checkpointer.setup()
        yield Genie(checkpointer)
