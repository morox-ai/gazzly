import asyncio
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import pytest
from httpx import Response
from litestar import Litestar
from litestar.testing import AsyncTestClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from gazzly.api.app import create_app
from gazzly.auth.accounts import sign_in
from gazzly.auth.google import GoogleIdentity
from gazzly.auth.invites import create_invite, revoke_invite
from gazzly.auth.middleware import SESSION_COOKIE
from gazzly.auth.routes import FLOW_COOKIE
from gazzly.db import SessionFactory
from gazzly.models import Invite, LoginSession, User
from gazzly.settings import Settings

Client = AsyncTestClient[Litestar]


async def new_invite(db: AsyncSession) -> tuple[int, str]:
    invite, token = await create_invite(db, "friends")
    await db.commit()
    return invite.id, token


async def begin(client: Client, **form: str) -> str:
    response = await client.post("/api/auth/google/login", data=form)
    assert response.status_code == 303
    return parse_qs(urlsplit(response.headers["location"]).query)["state"][0]


async def log_in(client: Client, code: str, **form: str) -> Response:
    state = await begin(client, **form)
    return await client.get("/api/auth/google/callback", params={"code": code, "state": state})


async def test_new_user_joins_with_invite(client: Client, db: AsyncSession) -> None:
    _, token = await new_invite(db)
    response = await log_in(client, "anna", invite=token, timezone="Europe/Belgrade")
    assert (response.status_code, response.headers["location"]) == (303, "/")
    me = await client.get("/api/me")
    assert me.json() == {"name": "Anna", "email": "anna@example.com", "timezone": "Europe/Belgrade"}


async def test_session_cookie_is_protected(client: Client, db: AsyncSession) -> None:
    _, token = await new_invite(db)
    response = await log_in(client, "anna", invite=token)
    cookie = next(c for c in response.headers.get_list("set-cookie") if c.startswith(SESSION_COOKIE))
    assert "HttpOnly" in cookie
    assert "samesite=lax" in cookie.lower()


@pytest.mark.parametrize("form", [{}, {"invite": "guess"}, {"invite": ""}])
async def test_new_user_without_valid_invite_is_rejected(
    client: Client, db: AsyncSession, form: dict[str, str]
) -> None:
    response = await log_in(client, "anna", **form)
    assert response.headers["location"] == "/?error=invite"
    assert await db.scalar(select(func.count()).select_from(User)) == 0
    assert (await client.get("/api/me")).status_code == 401


async def test_revoked_invite_does_not_work(client: Client, db: AsyncSession) -> None:
    invite_id, token = await new_invite(db)
    assert await revoke_invite(db, invite_id)
    assert not await revoke_invite(db, invite_id)
    await db.commit()
    response = await log_in(client, "anna", invite=token)
    assert response.headers["location"] == "/?error=invite"


async def test_existing_user_returns_without_invite(client: Client, db: AsyncSession) -> None:
    _, token = await new_invite(db)
    await log_in(client, "anna", invite=token, timezone="Asia/Tokyo")
    client.cookies.clear()
    response = await log_in(client, "anna", timezone="UTC")
    assert response.headers["location"] == "/"
    assert await db.scalar(select(func.count()).select_from(User)) == 1
    assert (await client.get("/api/me")).json()["timezone"] == "Asia/Tokyo"


@pytest.mark.parametrize("timezone", ["", "../etc/passwd"])
async def test_missing_timezone_is_filled_on_next_login(
    client: Client, db: AsyncSession, timezone: str
) -> None:
    _, token = await new_invite(db)
    await log_in(client, "anna", invite=token, timezone=timezone)
    assert (await client.get("/api/me")).json()["timezone"] is None
    await log_in(client, "anna", timezone="Asia/Tokyo")
    assert (await client.get("/api/me")).json()["timezone"] == "Asia/Tokyo"


async def test_simultaneous_first_logins_share_one_account(
    session_factory: SessionFactory, db: AsyncSession
) -> None:
    _, token = await new_invite(db)
    identity = GoogleIdentity(sub="sub-anna", email="anna@example.com", name="Anna")

    async def join() -> UUID:
        async with session_factory.begin() as own:
            return (await sign_in(own, identity, token, "UTC")).id

    async with asyncio.TaskGroup() as group:
        joins = [group.create_task(join()) for _ in range(5)]
    assert len({task.result() for task in joins}) == 1
    assert await db.scalar(select(func.count()).select_from(User)) == 1


async def test_each_session_sees_its_own_user(client: Client, db: AsyncSession) -> None:
    _, token = await new_invite(db)
    await log_in(client, "anna", invite=token)
    anna = client.cookies[SESSION_COOKIE]
    client.cookies.clear()
    await log_in(client, "boris", invite=token)
    assert (await client.get("/api/me")).json()["name"] == "Boris"
    client.cookies.clear()
    client.cookies.set(SESSION_COOKIE, anna)
    assert (await client.get("/api/me")).json()["name"] == "Anna"


async def test_callback_rejects_foreign_state(client: Client, db: AsyncSession) -> None:
    _, token = await new_invite(db)
    await begin(client, invite=token)
    response = await client.get("/api/auth/google/callback", params={"code": "anna", "state": "other"})
    assert response.headers["location"] == f"/join/{token}?error=expired"
    assert SESSION_COOKIE not in client.cookies


async def test_callback_without_login_cookie_is_rejected(client: Client) -> None:
    state = await begin(client)
    client.cookies.clear()
    response = await client.get("/api/auth/google/callback", params={"code": "anna", "state": state})
    assert response.headers["location"] == "/?error=expired"


async def test_callback_rejects_altered_login_cookie(client: Client) -> None:
    state = await begin(client)
    sealed = client.cookies[FLOW_COOKIE]
    client.cookies.clear()
    client.cookies.set(FLOW_COOKIE, sealed[:-4] + "AAAA")
    response = await client.get("/api/auth/google/callback", params={"code": "anna", "state": state})
    assert response.headers["location"] == "/?error=expired"


async def test_cancelled_consent_returns_home(client: Client) -> None:
    state = await begin(client)
    response = await client.get(
        "/api/auth/google/callback", params={"error": "access_denied", "state": state}
    )
    assert response.headers["location"] == "/?error=cancelled"


async def test_google_failure_returns_home(client: Client) -> None:
    response = await log_in(client, "broken-code")
    assert response.headers["location"] == "/?error=google"


async def test_logout_ends_session_on_server(client: Client, db: AsyncSession) -> None:
    _, token = await new_invite(db)
    await log_in(client, "anna", invite=token)
    session = client.cookies[SESSION_COOKIE]
    assert (await client.post("/api/auth/logout")).headers["location"] == "/"
    client.cookies.set(SESSION_COOKIE, session)
    assert (await client.get("/api/me")).status_code == 401


async def test_logout_without_session_returns_home(client: Client) -> None:
    client.cookies.set(SESSION_COOKIE, "gone")
    response = await client.post("/api/auth/logout")
    assert (response.status_code, response.headers["location"]) == (303, "/")


async def test_failed_login_returns_to_invite(client: Client, db: AsyncSession) -> None:
    _, token = await new_invite(db)
    state = await begin(client, invite=token)
    cancelled = await client.get("/api/auth/google/callback", params={"state": state})
    assert cancelled.headers["location"] == f"/join/{token}?error=cancelled"
    rejected = await log_in(client, "broken-code", invite=token)
    assert rejected.headers["location"] == f"/join/{token}?error=google"


async def test_invite_cannot_redirect_elsewhere(client: Client) -> None:
    response = await log_in(client, "broken-code", invite="../../evil.example/?a=")
    assert response.headers["location"] == "/join/..%2F..%2Fevil.example%2F%3Fa%3D?error=google"


async def test_expired_session_is_rejected(client: Client, db: AsyncSession) -> None:
    _, token = await new_invite(db)
    await log_in(client, "anna", invite=token)
    await db.execute(update(LoginSession).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    await db.commit()
    assert (await client.get("/api/me")).status_code == 401


async def test_secrets_are_stored_hashed(client: Client, db: AsyncSession) -> None:
    _, token = await new_invite(db)
    await log_in(client, "anna", invite=token)
    assert await db.scalar(select(Invite.token_hash)) != token
    assert await db.scalar(select(LoginSession.token_hash)) != client.cookies[SESSION_COOKIE]


async def test_login_explains_missing_google_setup(settings: Settings) -> None:
    unconfigured = settings.model_copy(update={"google_client_id": ""})
    async with AsyncTestClient(create_app(unconfigured), base_url="http://gazzly.local") as client:
        response = await client.post("/api/auth/google/login", data={}, follow_redirects=False)
    assert response.headers["location"] == "/?error=setup"


async def test_health_is_public(client: Client) -> None:
    assert (await client.get("/api/health")).json() == {"status": "ok"}
