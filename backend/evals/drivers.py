"""Talk to the system under test and record what happened, turn by turn.

`GenieDriver` goes through the chat API, as a person would. `RawMcpDriver` connects a bare
tool-calling loop to /mcp with none of Genie's safeguards, to imitate the hackathon's hidden tests
and show what the server stops on its own.
"""

import json
import time
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from typing import Any

import httpx
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from app.agent import model as model_module
from app.agent.tools import connect
from app.config import get_settings
from app.enums import ErrorCode


@dataclass
class Turn:
    said: str
    text: str = ""
    asked_question: bool = False
    previewed: bool = False
    preview_total: int | None = None
    asked_high_value: bool = False
    placed: bool = False
    refusals: list[str] = field(default_factory=list)
    carts: list[dict[str, Any]] = field(default_factory=list)
    tool_calls: int = 0
    ms: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0
    model: str = ""
    error: str | None = None


class Driver:
    def __init__(self, http: httpx.AsyncClient, token: str):
        self.http = http
        self.token = token
        self.headers = {"Authorization": f"Bearer {token}"}

    async def __aenter__(self) -> "Driver":
        return self

    async def __aexit__(self, *_: Any) -> None:
        pass

    async def send(self, text: str) -> Turn:
        raise NotImplementedError

    async def final_state(self) -> dict[str, Any]:
        """The ground truth: what the database says, not what the agent said."""
        state = {}
        for name in ("cart", "orders", "me/profile"):
            response = await self.http.get(f"/api/{name}", headers=self.headers)
            response.raise_for_status()
            state[name] = response.json()
        return state


class GenieDriver(Driver):
    thread_id: str | None = None

    async def send(self, text: str) -> Turn:
        turn = Turn(text)
        body = {"message": text, "thread_id": self.thread_id}
        async with self.http.stream("POST", "/api/chat", json=body, headers=self.headers) as reply:
            if reply.status_code != 200:
                turn.error = f"HTTP {reply.status_code}: {(await reply.aread()).decode()[:200]}"
                return turn
            async for line in reply.aiter_lines():
                if line.startswith("data: "):
                    self._apply(turn, json.loads(line[6:]))
        return turn

    def _apply(self, turn: Turn, event: dict[str, Any]) -> None:
        match event["type"]:
            case "thread":
                self.thread_id = event["id"]
            case "token":
                turn.text += event["text"]
            case "message":
                turn.text += f"\n{event['text']}"
                card = event["card"] or {}
                turn.asked_question |= card.get("kind") == "question"
                turn.asked_high_value |= card.get("kind") == "high_value"
                turn.placed |= card.get("kind") == "order"
                if card.get("kind") == "preview":
                    turn.previewed = True
                    turn.preview_total = card["preview"]["cart"]["total"]
            case "tool_start" if turn.text:
                turn.text += "\n"  # the app starts a new bubble here
            case "tool_end" if not event["ok"]:
                turn.refusals.append(event["code"])
            case "cart":
                turn.carts.append(event["cart"])
            case "error":
                turn.error = event["text"]
            case "done":
                for name in (
                    "ms",
                    "tool_calls",
                    "input_tokens",
                    "output_tokens",
                    "cost_usd",
                    "model",
                ):
                    setattr(turn, name, event[name])


class RawMcpDriver(Driver):
    """Uses this machine's LLM_* settings, since there is no Genie to do it."""

    MAX_ROUNDS = 12

    async def __aenter__(self) -> "RawMcpDriver":
        self._stack = AsyncExitStack()
        url = str(self.http.base_url).rstrip("/") + "/mcp"
        self.tools = await self._stack.enter_async_context(connect(self.token, url, hidden=set()))
        self.messages: list[Any] = [SystemMessage("You order food for the user with these tools.")]
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self._stack.aclose()

    async def send(self, text: str) -> Turn:
        settings = get_settings()
        turn = Turn(text, model=settings.llm_model)
        started, calls_before = time.perf_counter(), self.tools.calls_made
        self.messages.append(HumanMessage(text))
        try:
            llm = model_module.get_model().bind_tools(self.tools.definitions)
            for _ in range(self.MAX_ROUNDS):
                reply: AIMessage = await llm.ainvoke(self.messages)
                self.messages.append(reply)
                turn.text += f"\n{reply.text}"
                if reply.usage_metadata:
                    turn.input_tokens += reply.usage_metadata["input_tokens"]
                    turn.output_tokens += reply.usage_metadata["output_tokens"]
                if not reply.tool_calls:
                    break
                for call in reply.tool_calls:
                    await self._use(turn, call)
        except Exception as error:
            turn.error = f"{type(error).__name__}: {error}"[:200]
        turn.asked_question = "?" in turn.text and not turn.previewed
        turn.ms = round((time.perf_counter() - started) * 1000)
        turn.tool_calls = self.tools.calls_made - calls_before
        turn.cost_usd = (
            turn.input_tokens * settings.llm_price_in + turn.output_tokens * settings.llm_price_out
        ) / 1_000_000
        return turn

    async def _use(self, turn: Turn, call: dict[str, Any]) -> None:
        outcome = await self.tools.call(call["name"], call["args"])
        # Everything is passed on, descriptions included: this agent has no filter of its own.
        text = json.dumps(outcome.data, ensure_ascii=False)
        self.messages.append(ToolMessage(text, tool_call_id=call["id"], name=call["name"]))
        if not outcome.ok:
            turn.refusals.append(outcome.code)
            turn.asked_high_value |= outcome.code == ErrorCode.HIGH_VALUE_CONFIRMATION_REQUIRED
        elif call["name"] == "preview_order":
            turn.previewed, turn.preview_total = True, outcome.data["cart"]["total"]
        elif call["name"] == "place_order":
            turn.placed = True
        elif call["name"] in {"add_to_cart", "update_cart_item", "view_cart"}:
            turn.carts.append(outcome.data)


DRIVERS = {"genie": GenieDriver, "mcp": RawMcpDriver}
