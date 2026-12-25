"""Genie's hands: a plain MCP client. Genie reaches Twiggy no other way."""

import json
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from app.config import get_settings
from app.schemas import OrderOut

# Genie never offers these to the model. graph.py calls them itself, after the user's yes.
CODE_ONLY = {"place_order"}


class HiddenBecause(StrEnum):
    """Why a tool isn't offered right now."""

    EMPTY_CART = "EMPTY_CART"
    NO_ORDERS = "NO_ORDERS"
    NOTHING_TO_CANCEL = "NOTHING_TO_CANCEL"


def hidden_tools(cart: dict[str, Any], history: list[OrderOut]) -> dict[str, HiddenBecause]:
    """Least privilege: tools that can't do anything useful for this user at this moment.

    Decided from facts, not from the user's words, so no wording can bring a tool back. preview_order
    stays: the model often adds a dish and previews it in one step.
    """
    hidden = {}
    if not cart.get("items"):
        hidden["update_cart_item"] = HiddenBecause.EMPTY_CART
    if not history:
        hidden["track_order"] = HiddenBecause.NO_ORDERS
        hidden["cancel_order"] = HiddenBecause.NO_ORDERS
    elif not any(order.can_cancel for order in history):
        hidden["cancel_order"] = HiddenBecause.NOTHING_TO_CANCEL
    return hidden


# Left out of what the model reads: it doesn't need them, and descriptions are third-party text.
HIDDEN_KEYS = {"description", "description_filtered", "open_hours", "price_band", "city"}


@dataclass(frozen=True)
class ToolOutcome:
    ok: bool
    code: str
    data: dict[str, Any]
    ms: int

    def for_model(self) -> str:
        return json.dumps(_compact(self.data), ensure_ascii=False, separators=(",", ":"))


def _compact(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _compact(v) for k, v in value.items() if v is not None and k not in HIDDEN_KEYS}
    if isinstance(value, list):
        return [_compact(v) for v in value]
    return value


class TwiggyTools:
    def __init__(self, client: Client, definitions: list[dict[str, Any]]):
        self._client = client
        self.definitions = definitions
        self.calls_made = 0

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolOutcome:
        self.calls_made += 1
        started = time.perf_counter()
        result = await self._client.call_tool(name, arguments)
        ms = round((time.perf_counter() - started) * 1000)
        if not result.is_error:
            return ToolOutcome(True, "OK", result.structured_content or {}, ms)
        text = result.content[0].text if result.content else "Tool failed"
        try:
            data = json.loads(text)
            return ToolOutcome(False, data["error"]["code"], data, ms)
        except (ValueError, KeyError, TypeError):
            # The SDK's own message, for arguments that don't fit the schema.
            data = {"error": {"code": "BAD_ARGUMENTS", "message": text}}
            return ToolOutcome(False, "BAD_ARGUMENTS", data, ms)


@asynccontextmanager
async def connect(
    token: str, url: str | None = None, hidden: set[str] = CODE_ONLY
) -> AsyncIterator[TwiggyTools]:
    """Open /mcp as this user and describe its tools in the format chat models expect."""
    async with (
        httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=30) as http,
        Client(streamable_http_client(url or get_settings().mcp_url, http_client=http)) as client,
    ):
        definitions = [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description or "",
                    "parameters": tool.input_schema,
                },
            }
            for tool in (await client.list_tools()).tools
            if tool.name not in hidden
        ]
        yield TwiggyTools(client, definitions)
