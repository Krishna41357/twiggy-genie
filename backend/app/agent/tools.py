"""Genie's hands: a plain MCP client. Genie reaches Twiggy no other way."""

import json
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from app.config import get_settings

# Genie never offers these to the model. graph.py calls them itself, after the user's yes.
CODE_ONLY = {"place_order"}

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
        if value.get("added_by"):  # a friend typed the name, so the model gets only the fact
            value = value | {"added_by": "a friend"}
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
