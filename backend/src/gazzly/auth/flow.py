import base64
import hashlib
from datetime import UTC, datetime, timedelta
from typing import Self

import jwt
from pydantic import BaseModel, ValidationError

from gazzly.auth.tokens import generate_token
from gazzly.exceptions import InvalidLoginFlowError

FLOW_LIFETIME = timedelta(minutes=10)
ALGORITHM = "HS256"
AUDIENCE = "gazzly:google-login"


class LoginFlow(BaseModel):
    state: str
    nonce: str
    verifier: str
    invite: str | None = None
    timezone: str | None = None

    @classmethod
    def begin(cls, invite: str | None, timezone: str | None) -> Self:
        return cls(
            state=generate_token(),
            nonce=generate_token(),
            verifier=generate_token(),
            invite=invite,
            timezone=timezone,
        )

    @property
    def challenge(self) -> str:
        digest = hashlib.sha256(self.verifier.encode()).digest()
        return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()

    def seal(self, key: str) -> str:
        claims = {**self.model_dump(), "aud": AUDIENCE, "exp": datetime.now(UTC) + FLOW_LIFETIME}
        return jwt.encode(claims, key, algorithm=ALGORITHM)

    @classmethod
    def unseal(cls, sealed: str, key: str) -> Self:
        try:
            claims = jwt.decode(
                sealed, key, algorithms=[ALGORITHM], audience=AUDIENCE, options={"require": ["exp", "aud"]}
            )
            return cls.model_validate(claims)
        except (jwt.PyJWTError, ValidationError) as err:
            raise InvalidLoginFlowError("login flow is missing, expired or altered") from err
