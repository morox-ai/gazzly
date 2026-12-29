from typing import Any

from litestar.connection import ASGIConnection
from litestar.exceptions import NotAuthorizedException
from litestar.middleware import AbstractAuthenticationMiddleware, AuthenticationResult

from gazzly.auth.sessions import find_session_user

SESSION_COOKIE = "gazzly_session"


class SessionMiddleware(AbstractAuthenticationMiddleware):
    async def authenticate_request(
        self, connection: ASGIConnection[Any, Any, Any, Any]
    ) -> AuthenticationResult:
        token = connection.cookies.get(SESSION_COOKIE)
        if not token:
            raise NotAuthorizedException
        async with connection.app.state.session_factory() as db:
            user = await find_session_user(db, token)
        if user is None:
            raise NotAuthorizedException
        return AuthenticationResult(user=user, auth=token)
