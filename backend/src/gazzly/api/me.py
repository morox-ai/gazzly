from typing import Annotated, Any
from zoneinfo import available_timezones

from litestar import Request, get, patch
from litestar.di import NamedDependency
from litestar.params import JSONBody
from pydantic import AfterValidator, BaseModel, ConfigDict
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from gazzly.models import User


def check_timezone(name: str) -> str:
    if name not in available_timezones():
        raise ValueError("unknown timezone")
    return name


class Me(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    email: str
    timezone: str | None


class MeChange(BaseModel):
    timezone: Annotated[str, AfterValidator(check_timezone)]


@get("/api/me")
async def get_me(request: Request[User, str, Any]) -> Me:
    return Me.model_validate(request.user)


@patch("/api/me")
async def update_me(
    request: Request[User, str, Any], data: JSONBody[MeChange], db: NamedDependency[AsyncSession]
) -> Me:
    await db.execute(update(User).where(User.id == request.user.id).values(timezone=data.timezone))
    return Me(name=request.user.name, email=request.user.email, timezone=data.timezone)
