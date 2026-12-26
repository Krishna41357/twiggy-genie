"""Tests run against a real Postgres and a real HTTP server, through the real MCP client."""

import asyncio
import os
import socket

os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://twiggy:twiggy@localhost:5432/twiggy_test"
)
os.environ["SIM_BACKGROUND"] = "false"  # tests move the clock themselves
os.environ["WEATHER_URL"] = ""  # tests never call the real service
os.environ["EVAL_TOKENS_PER_MINUTE"] = "100000"
os.environ["AUTH_REQUESTS_PER_MINUTE"] = "100000"

import httpx
import httpx2
import pytest
import uvicorn
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from app.config import get_settings
from app.db import engine, session_scope
from app.main import app
from app.models import Base
from app.seed import seed
from tests.helpers import Shopper


@pytest.fixture(scope="session")
async def base_url():
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    async with session_scope() as session:
        await seed(session)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    get_settings().mcp_url = f"http://127.0.0.1:{port}/mcp"
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="warning"))
    task = asyncio.create_task(server.serve())
    while not server.started:  # noqa: ASYNC110
        await asyncio.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    await task


@pytest.fixture
async def http(base_url):
    async with httpx.AsyncClient(base_url=base_url) as client:
        yield client


@pytest.fixture
async def shopper(http, base_url):
    """`await shopper(diet="veg", ...)` signs in a fresh eval user and connects over MCP."""
    opened = []

    async def connect(
        diet="nonveg", allergens=(), city="Bengaluru", budget=5000, mode="auto"
    ) -> Shopper:
        body = {"diet": diet, "allergens": list(allergens), "city": city, "budget": budget}
        response = await http.post("/api/eval/token", json=body)
        assert response.status_code == 200, response.text
        token = response.json()["token"]
        transport_client = httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"})
        client = Client(
            streamable_http_client(f"{base_url}/mcp", http_client=transport_client), mode=mode
        )
        ready, done = asyncio.Event(), asyncio.Event()

        async def hold() -> None:
            # Enter and leave in the same task, as the client's task group requires.
            async with transport_client, client:
                ready.set()
                await done.wait()

        task = asyncio.create_task(hold())
        await asyncio.wait({task, asyncio.create_task(ready.wait())}, return_when="FIRST_COMPLETED")
        if task.done():
            task.result()
        opened.append((task, done))
        return Shopper(client, token)

    yield connect
    for task, done in opened:
        done.set()
        await task
