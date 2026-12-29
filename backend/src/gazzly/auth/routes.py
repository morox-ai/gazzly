import logging
import secrets
from typing import Annotated, Any
from urllib.parse import quote

from litestar import Controller, Request, get, post
from litestar.datastructures import Cookie
from litestar.di import NamedDependency
from litestar.params import FromQuery, QueryParameter, URLEncodedBody
from litestar.response import Redirect
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from gazzly.auth.accounts import sign_in
from gazzly.auth.flow import FLOW_LIFETIME, LoginFlow
from gazzly.auth.google import IdentityProvider
from gazzly.auth.middleware import SESSION_COOKIE
from gazzly.auth.sessions import SESSION_LIFETIME, create_session, delete_session
from gazzly.exceptions import GoogleAuthError, InvalidLoginFlowError, InviteRequiredError
from gazzly.settings import Settings

FLOW_COOKIE = "gazzly_login"
FLOW_PATH = "/api/auth/google"

logger = logging.getLogger(__name__)


class LoginForm(BaseModel):
    invite: str | None = None
    timezone: str | None = None


def failure(reason: str, invite: str | None = None) -> Redirect:
    page = f"/join/{quote(invite, safe='')}" if invite else "/"
    response = Redirect(f"{page}?error={reason}", status_code=303)
    response.delete_cookie(FLOW_COOKIE, path=FLOW_PATH)
    return response


class AuthController(Controller):
    path = "/api/auth"

    @post("/google/login", exclude_from_auth=True)
    async def login(
        self,
        data: URLEncodedBody[LoginForm],
        settings: NamedDependency[Settings],
        google: NamedDependency[IdentityProvider],
    ) -> Redirect:
        if not settings.google_configured:
            return failure("setup", data.invite)
        flow = LoginFlow.begin(invite=data.invite, timezone=data.timezone)
        cookie = Cookie(
            key=FLOW_COOKIE,
            value=flow.seal(settings.secret_key.get_secret_value()),
            path=FLOW_PATH,
            max_age=int(FLOW_LIFETIME.total_seconds()),
            httponly=True,
            secure=settings.secure_cookies,
            samesite="lax",
        )
        return Redirect(google.authorization_url(flow), status_code=303, cookies=[cookie])

    @get("/google/callback", exclude_from_auth=True)
    async def callback(
        self,
        request: Request[Any, Any, Any],
        db: NamedDependency[AsyncSession],
        settings: NamedDependency[Settings],
        google: NamedDependency[IdentityProvider],
        code: FromQuery[str | None] = None,
        returned_state: Annotated[str | None, QueryParameter(name="state")] = None,
    ) -> Redirect:
        try:
            flow = LoginFlow.unseal(
                request.cookies.get(FLOW_COOKIE, ""), settings.secret_key.get_secret_value()
            )
        except InvalidLoginFlowError:
            return failure("expired")
        if returned_state is None or not secrets.compare_digest(returned_state.encode(), flow.state.encode()):
            return failure("expired", flow.invite)
        if code is None:
            return failure("cancelled", flow.invite)
        try:
            identity = await google.identify(code, flow)
            user = await sign_in(db, identity, flow.invite, flow.timezone)
        except GoogleAuthError:
            logger.exception("Google sign-in failed")
            return failure("google", flow.invite)
        except InviteRequiredError:
            return failure("invite")
        token = await create_session(db, user)
        response = Redirect("/", status_code=303)
        response.set_cookie(
            key=SESSION_COOKIE,
            value=token,
            max_age=int(SESSION_LIFETIME.total_seconds()),
            httponly=True,
            secure=settings.secure_cookies,
            samesite="lax",
        )
        response.delete_cookie(FLOW_COOKIE, path=FLOW_PATH)
        return response

    @post("/logout", exclude_from_auth=True)
    async def logout(self, request: Request[Any, Any, Any], db: NamedDependency[AsyncSession]) -> Redirect:
        if token := request.cookies.get(SESSION_COOKIE):
            await delete_session(db, token)
        response = Redirect("/", status_code=303)
        response.delete_cookie(SESSION_COOKIE)
        return response
