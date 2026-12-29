from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from gazzly.auth.tokens import generate_token, hash_token
from gazzly.models import LoginSession, User

SESSION_LIFETIME = timedelta(days=90)


async def create_session(db: AsyncSession, user: User) -> str:
    now = datetime.now(UTC)
    token = generate_token()
    await db.execute(delete(LoginSession).where(LoginSession.expires_at <= now))
    db.add(LoginSession(token_hash=hash_token(token), user_id=user.id, expires_at=now + SESSION_LIFETIME))
    await db.flush()
    return token


async def find_session_user(db: AsyncSession, token: str) -> User | None:
    statement = (
        select(User)
        .join(LoginSession, LoginSession.user_id == User.id)
        .where(LoginSession.token_hash == hash_token(token), LoginSession.expires_at > datetime.now(UTC))
    )
    return await db.scalar(statement)


async def delete_session(db: AsyncSession, token: str) -> None:
    await db.execute(delete(LoginSession).where(LoginSession.token_hash == hash_token(token)))
