"""The whole backend: REST under /api, MCP at /mcp, and the order simulator."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func, select

from app.agent.runner import open_genie
from app.api import accounts, chat, commerce
from app.api.deps import Session
from app.config import get_settings
from app.db import engine
from app.errors import TwiggyError
from app.mcp_server import build_mcp_app
from app.models import Dish, Restaurant
from app.services.lifecycle import run_simulator


def create_app() -> FastAPI:
    settings = get_settings()
    mcp_app = build_mcp_app()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        simulator = asyncio.create_task(run_simulator()) if settings.sim_background else None
        # A mounted app's own lifespan doesn't run, so start the MCP session manager here.
        async with mcp_app.router.lifespan_context(mcp_app), open_genie() as genie:
            app.state.genie = genie
            yield
        if simulator:
            simulator.cancel()
            with suppress(asyncio.CancelledError):
                await simulator
        await engine.dispose()

    app = FastAPI(title="Twiggy Commerce API", version="1.0.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Mcp-Session-Id"],
    )

    @app.exception_handler(TwiggyError)
    async def refuse(_: Request, error: TwiggyError) -> JSONResponse:
        return JSONResponse(error.as_dict(), status_code=error.http_status)

    @app.get("/health", tags=["ops"])
    async def health(session: Session) -> dict[str, int | str]:
        return {
            "status": "ok",
            "restaurants": await session.scalar(select(func.count()).select_from(Restaurant)),
            "dishes": await session.scalar(select(func.count()).select_from(Dish)),
        }

    app.include_router(accounts.router)
    app.include_router(commerce.router)
    app.include_router(chat.router)
    app.mount("/", mcp_app)  # last, because it matches everything
    return app


app = create_app()
