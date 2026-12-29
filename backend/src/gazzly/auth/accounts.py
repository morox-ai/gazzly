from zoneinfo import available_timezones

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from gazzly.auth.google import GoogleIdentity
from gazzly.auth.invites import is_invite_valid
from gazzly.exceptions import InviteRequiredError
from gazzly.models import User


def known_timezone(name: str | None) -> str | None:
    return name if name in available_timezones() else None


async def sign_in(
    db: AsyncSession, identity: GoogleIdentity, invite: str | None, timezone: str | None
) -> User:
    find_user = select(User).where(User.google_sub == identity.sub)
    user = await db.scalar(find_user)
    if user is None:
        if invite is None or not await is_invite_valid(db, invite):
            raise InviteRequiredError("a new account needs a valid invite")
        await db.execute(
            insert(User)
            .values(google_sub=identity.sub, email=identity.email, name=identity.name or identity.email)
            .on_conflict_do_nothing(index_elements=[User.google_sub])
        )
        user = (await db.scalars(find_user)).one()
    user.email = identity.email
    user.name = identity.name or user.name
    user.timezone = user.timezone or known_timezone(timezone)
    await db.flush()
    return user
