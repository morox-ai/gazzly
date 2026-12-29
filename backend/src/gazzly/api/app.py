from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import httpx
from litestar import Litestar, get
from litestar.datastructures import State
from litestar.di import NamedDependency, Provide
from litestar.logging import LoggingConfig
from litestar.middleware import DefineMiddleware
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from gazzly.api.articles import ArticlesController
from gazzly.api.editions import EditionsController
from gazzly.api.me import get_me, update_me
from gazzly.api.profile import ProfileController, get_onboarding
from gazzly.api.sources import SourcesController
from gazzly.auth.google import GoogleClient, IdentityProvider
from gazzly.auth.middleware import SessionMiddleware
from gazzly.auth.routes import AuthController
from gazzly.db import create_engine, create_session_factory
from gazzly.ingest.fetcher import Fetcher, open_fetcher
from gazzly.settings import Settings, load_settings


@get("/api/health", exclude_from_auth=True)
async def health(db: NamedDependency[AsyncSession]) -> dict[str, str]:
    await db.execute(text("select 1"))
    return {"status": "ok"}


async def provide_db(state: State) -> AsyncGenerator[AsyncSession]:
    async with state.session_factory.begin() as db:
        yield db


async def provide_sessions(state: State) -> async_sessionmaker[AsyncSession]:
    return state.session_factory


async def provide_settings(state: State) -> Settings:
    return state.settings


async def provide_fetcher(state: State) -> Fetcher:
    return state.fetcher


async def provide_google(state: State) -> IdentityProvider:
    return state.google


def create_app(
    settings: Settings | None = None,
    google: IdentityProvider | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Litestar:
    settings = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: Litestar) -> AsyncGenerator[None]:
        engine = create_engine(settings.database.url)
        async with httpx.AsyncClient(timeout=10) as http, open_fetcher(transport) as fetcher:
            app.state.session_factory = create_session_factory(engine)
            app.state.settings = settings
            app.state.fetcher = fetcher
            app.state.google = google or GoogleClient(settings, http)
            yield
        await engine.dispose()

    return Litestar(
        route_handlers=[
            health,
            get_me,
            update_me,
            get_onboarding,
            AuthController,
            SourcesController,
            EditionsController,
            ArticlesController,
            ProfileController,
        ],
        dependencies={
            "db": Provide(provide_db),
            "sessions": Provide(provide_sessions),
            "settings": Provide(provide_settings),
            "google": Provide(provide_google),
            "fetcher": Provide(provide_fetcher),
        },
        middleware=[DefineMiddleware(SessionMiddleware)],
        lifespan=[lifespan],
        logging_config=LoggingConfig(log_exceptions="always", disable_stack_trace={400, 401, 404, 405}),
        openapi_config=None,
    )
