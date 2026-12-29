from collections.abc import Sequence

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from gazzly.auth.tokens import generate_token, hash_token
from gazzly.models import Invite


async def create_invite(db: AsyncSession, label: str) -> tuple[Invite, str]:
    token = generate_token()
    invite = Invite(token_hash=hash_token(token), label=label)
    db.add(invite)
    await db.flush()
    return invite, token


async def list_invites(db: AsyncSession) -> Sequence[Invite]:
    return (await db.scalars(select(Invite).order_by(Invite.id))).all()


async def revoke_invite(db: AsyncSession, invite_id: int) -> bool:
    statement = (
        update(Invite)
        .where(Invite.id == invite_id, Invite.revoked_at.is_(None))
        .values(revoked_at=func.now())
        .returning(Invite.id)
    )
    return await db.scalar(statement) is not None


async def is_invite_valid(db: AsyncSession, token: str) -> bool:
    statement = select(Invite.id).where(Invite.token_hash == hash_token(token), Invite.revoked_at.is_(None))
    return await db.scalar(statement) is not None
