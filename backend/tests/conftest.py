import asyncio
import os
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from pathlib import Path

import asyncpg
import httpx
import pytest
from alembic import command
from alembic.config import Config
from dotenv import dotenv_values
from litestar import Litestar
from litestar.testing import AsyncTestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from gazzly.api.app import create_app
from gazzly.auth.flow import LoginFlow
from gazzly.auth.google import GoogleIdentity
from gazzly.auth.middleware import SESSION_COOKIE
from gazzly.auth.sessions import create_session
from gazzly.db import SessionFactory, create_engine, create_session_factory
from gazzly.exceptions import GoogleAuthError
from gazzly.ingest.fetcher import Fetcher, open_fetcher
from gazzly.models import Base, User
from gazzly.settings import DatabaseSettings, Settings

ROOT = Path(__file__).resolve().parents[1]
TEST_DATABASE = "gazzly_test"


class FakeGoogle:
    def __init__(self) -> None:
        self.identities = {
            "anna": GoogleIdentity(sub="sub-anna", email="anna@example.com", name="Anna"),
            "boris": GoogleIdentity(sub="sub-boris", email="boris@example.com", name="Boris"),
        }

    def authorization_url(self, flow: LoginFlow) -> str:
        return f"https://google.test/auth?state={flow.state}"

    async def identify(self, code: str, flow: LoginFlow) -> GoogleIdentity:
        if code not in self.identities:
            raise GoogleAuthError("unknown code")
        return self.identities[code]


def server_database() -> DatabaseSettings:
    env = dotenv_values(ROOT.parent / ".env")
    defaults = {"port": 55432, "password": env.get("GAZZLY_DB_PASSWORD")}
    overrides = {
        key: value
        for key in ("host", "port", "password")
        if (value := os.environ.get(f"GAZZLY_TEST_DB_{key.upper()}"))
    }
    return DatabaseSettings.model_validate(defaults | overrides)


async def recreate_database(server: DatabaseSettings) -> None:
    connection = await asyncpg.connect(
        host=server.host,
        port=server.port,
        user=server.user,
        password=server.password.get_secret_value(),
        database=server.name,
    )
    try:
        await connection.execute(f"drop database if exists {TEST_DATABASE} with (force)")
        await connection.execute(f"create database {TEST_DATABASE}")
    finally:
        await connection.close()


@pytest.fixture(scope="session")
def database() -> Iterator[DatabaseSettings]:
    server = server_database()
    asyncio.run(recreate_database(server))
    database = server.model_copy(update={"name": TEST_DATABASE})
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("GAZZLY_DB_HOST", database.host)
        patch.setenv("GAZZLY_DB_PORT", str(database.port))
        patch.setenv("GAZZLY_DB_PASSWORD", database.password.get_secret_value())
        patch.setenv("GAZZLY_DB_NAME", database.name)
        command.upgrade(Config(toml_file=ROOT / "pyproject.toml"), "head")
        yield database


@pytest.fixture(scope="session")
def settings(database: DatabaseSettings) -> Settings:
    return Settings.model_validate(
        {
            "database": database,
            "secret_key": "test-secret-key-that-is-long-enough",
            "google_client_id": "client-id",
            "google_client_secret": "client-secret",
        }
    )


@pytest.fixture(scope="session")
async def session_factory(database: DatabaseSettings) -> AsyncIterator[SessionFactory]:
    engine = create_engine(database.url)
    yield create_session_factory(engine)
    await engine.dispose()


@pytest.fixture(autouse=True)
async def clean_tables(session_factory: SessionFactory) -> AsyncIterator[None]:
    yield
    tables = ", ".join(Base.metadata.tables)
    async with session_factory.begin() as db:
        await db.execute(text(f"truncate {tables} restart identity cascade"))


@pytest.fixture
async def db(session_factory: SessionFactory) -> AsyncIterator[AsyncSession]:
    async with session_factory() as session:
        yield session


@pytest.fixture
def google() -> FakeGoogle:
    return FakeGoogle()


class FakeWeb:
    def __init__(self) -> None:
        self.pages: dict[str, httpx.Response] = {}
        self.requests: list[httpx.Request] = []
        self.transport = httpx.MockTransport(self._respond)

    def add(self, url: str, body: str | bytes = "", status: int = 200, **headers: str) -> None:
        content = body.encode() if isinstance(body, str) else body
        self.pages[url] = httpx.Response(status, content=content, headers=headers)

    def _respond(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        page = self.pages.get(str(request.url))
        if page is None:
            return httpx.Response(404)
        if page.headers.get("etag") and page.headers["etag"] == request.headers.get("if-none-match"):
            return httpx.Response(304)
        return httpx.Response(page.status_code, content=page.content, headers=page.headers)


@pytest.fixture
def web() -> FakeWeb:
    return FakeWeb()


@pytest.fixture
async def fetcher(web: FakeWeb) -> AsyncIterator[Fetcher]:
    async with open_fetcher(web.transport) as ready:
        yield ready


@pytest.fixture
async def client(
    settings: Settings, google: FakeGoogle, web: FakeWeb
) -> AsyncIterator[AsyncTestClient[Litestar]]:
    app = create_app(settings, google, web.transport)
    async with AsyncTestClient(app, base_url="http://gazzly.local") as test_client:
        test_client.follow_redirects = False
        yield test_client


type Authenticate = Callable[[str], Awaitable[dict[str, str]]]


@pytest.fixture
def authenticate(session_factory: SessionFactory) -> Authenticate:
    async def create(name: str) -> dict[str, str]:
        async with session_factory.begin() as db:
            user = User(google_sub=name, email=f"{name}@example.com", name=name)
            db.add(user)
            await db.flush()
            return {"cookie": f"{SESSION_COOKIE}={await create_session(db, user)}"}

    return create
