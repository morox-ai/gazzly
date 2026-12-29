import json
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from gazzly.auth.flow import LoginFlow
from gazzly.auth.google import TOKEN_URL, GoogleClient, GoogleIdentity
from gazzly.exceptions import GoogleAuthError
from gazzly.settings import Settings

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def claims(flow: LoginFlow, **changes: Any) -> dict[str, Any]:
    now = datetime.now(UTC)
    return {
        "iss": "https://accounts.google.com",
        "aud": "client-id",
        "sub": "42",
        "email": "anna@example.com",
        "name": "Anna",
        "nonce": flow.nonce,
        "iat": now,
        "exp": now + timedelta(hours=1),
        **changes,
    }


async def identify(settings: Settings, flow: LoginFlow, id_token: str, status: int = 200) -> GoogleIdentity:
    def respond(request: httpx.Request) -> httpx.Response:
        if str(request.url) == TOKEN_URL:
            form = parse_qs(request.content.decode())
            assert form["code_verifier"] == [flow.verifier]
            assert form["redirect_uri"] == ["http://localhost:8080/api/auth/google/callback"]
            return httpx.Response(status, json={"id_token": id_token})
        jwk = json.loads(RSAAlgorithm.to_jwk(KEY.public_key()))
        return httpx.Response(200, json={"keys": [{**jwk, "kid": "k1", "alg": "RS256", "use": "sig"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        return await GoogleClient(settings, http).identify("code", flow)


def sign(payload: dict[str, Any], key: rsa.RSAPrivateKey = KEY, kid: str = "k1") -> str:
    return jwt.encode(payload, key, algorithm="RS256", headers={"kid": kid})


async def test_valid_token_gives_identity(settings: Settings) -> None:
    flow = LoginFlow.begin(None, None)
    identity = await identify(settings, flow, sign(claims(flow)))
    assert identity == GoogleIdentity(sub="42", email="anna@example.com", name="Anna")


@pytest.mark.parametrize(
    "changes",
    [
        {"nonce": "other"},
        {"aud": "another-client"},
        {"iss": "https://evil.example"},
        {"exp": datetime(2020, 1, 1, tzinfo=UTC)},
    ],
)
async def test_unexpected_claims_are_rejected(settings: Settings, changes: dict[str, Any]) -> None:
    flow = LoginFlow.begin(None, None)
    with pytest.raises(GoogleAuthError):
        await identify(settings, flow, sign(claims(flow, **changes)))


async def test_foreign_signature_is_rejected(settings: Settings) -> None:
    flow = LoginFlow.begin(None, None)
    with pytest.raises(GoogleAuthError):
        await identify(settings, flow, sign(claims(flow), key=OTHER_KEY))


async def test_unknown_signing_key_is_rejected(settings: Settings) -> None:
    flow = LoginFlow.begin(None, None)
    with pytest.raises(GoogleAuthError):
        await identify(settings, flow, sign(claims(flow), kid="k2"))


async def test_failed_exchange_is_rejected(settings: Settings) -> None:
    flow = LoginFlow.begin(None, None)
    with pytest.raises(GoogleAuthError):
        await identify(settings, flow, "", status=400)


def test_authorization_url_carries_flow(settings: Settings) -> None:
    flow = LoginFlow.begin("invite", None)
    url = GoogleClient(settings, httpx.AsyncClient()).authorization_url(flow)
    query = parse_qs(urlsplit(url).query)
    assert query["state"] == [flow.state]
    assert query["nonce"] == [flow.nonce]
    assert query["code_challenge"] == [flow.challenge]
    assert query["scope"] == ["openid email profile"]
    assert "invite" not in url
