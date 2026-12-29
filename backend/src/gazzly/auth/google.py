import secrets
from typing import Protocol, runtime_checkable
from urllib.parse import urlencode

import httpx
import jwt
from pydantic import BaseModel, ValidationError

from gazzly.auth.flow import LoginFlow
from gazzly.exceptions import GoogleAuthError
from gazzly.settings import Settings

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
CERTS_URL = "https://www.googleapis.com/oauth2/v3/certs"
ISSUERS = ["https://accounts.google.com", "accounts.google.com"]


class GoogleIdentity(BaseModel):
    sub: str
    email: str
    name: str = ""


@runtime_checkable
class IdentityProvider(Protocol):
    def authorization_url(self, flow: LoginFlow) -> str: ...

    async def identify(self, code: str, flow: LoginFlow) -> GoogleIdentity: ...


class GoogleClient:
    def __init__(self, settings: Settings, http: httpx.AsyncClient) -> None:
        self._settings = settings
        self._http = http

    def authorization_url(self, flow: LoginFlow) -> str:
        query = urlencode(
            {
                "client_id": self._settings.google_client_id,
                "redirect_uri": self._settings.google_redirect_uri,
                "response_type": "code",
                "scope": "openid email profile",
                "state": flow.state,
                "nonce": flow.nonce,
                "code_challenge": flow.challenge,
                "code_challenge_method": "S256",
                "prompt": "select_account",
            }
        )
        return f"{AUTHORIZE_URL}?{query}"

    async def identify(self, code: str, flow: LoginFlow) -> GoogleIdentity:
        try:
            id_token = await self._exchange(code, flow)
            claims = await self._verify(id_token)
            identity = GoogleIdentity.model_validate(claims)
        except (httpx.HTTPError, jwt.PyJWTError, ValidationError, KeyError, ValueError) as err:
            raise GoogleAuthError("Google sign-in could not be verified") from err
        if not secrets.compare_digest(str(claims.get("nonce", "")), flow.nonce):
            raise GoogleAuthError("Google returned an unexpected nonce")
        return identity

    async def _exchange(self, code: str, flow: LoginFlow) -> str:
        response = await self._http.post(
            TOKEN_URL,
            data={
                "client_id": self._settings.google_client_id,
                "client_secret": self._settings.google_client_secret.get_secret_value(),
                "code": code,
                "code_verifier": flow.verifier,
                "grant_type": "authorization_code",
                "redirect_uri": self._settings.google_redirect_uri,
            },
        )
        response.raise_for_status()
        return response.json()["id_token"]

    async def _verify(self, id_token: str) -> dict[str, object]:
        response = await self._http.get(CERTS_URL)
        response.raise_for_status()
        key = jwt.PyJWKSet.from_dict(response.json())[jwt.get_unverified_header(id_token)["kid"]]
        return jwt.decode(
            id_token,
            key,
            algorithms=["RS256"],
            audience=self._settings.google_client_id,
            issuer=ISSUERS,
            leeway=30,
            options={"require": ["exp", "iat", "sub", "aud", "iss"]},
        )
