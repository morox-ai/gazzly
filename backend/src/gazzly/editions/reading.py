from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import ColumnElement, and_, exists, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from gazzly.exceptions import ArticleNotFoundError, EditionNotFoundError
from gazzly.models import (
    Article,
    DownReason,
    Edition,
    EditionItem,
    LinkClick,
    Reaction,
    Source,
    UserSource,
    Vote,
)

ARCHIVE_LENGTH = 60


@dataclass(frozen=True, slots=True)
class Entry:
    item: EditionItem
    article: Article
    source: Source
    other_sources: int
    vote: Vote | None
    reason: DownReason | None


def published(user_id: UUID) -> ColumnElement[bool]:
    return and_(Edition.user_id == user_id, Edition.publish_at <= datetime.now(UTC))


async def list_dates(db: AsyncSession, user_id: UUID) -> Sequence[date]:
    statement = select(Edition.date).where(published(user_id)).order_by(Edition.date.desc())
    return (await db.scalars(statement.limit(ARCHIVE_LENGTH))).all()


async def open_edition(db: AsyncSession, user_id: UUID, day: date | None) -> Edition:
    statement = select(Edition).where(published(user_id)).order_by(Edition.date.desc()).limit(1)
    edition = await db.scalar(statement.where(Edition.date == day) if day else statement)
    if edition is None:
        raise EditionNotFoundError("there is no such edition")
    if edition.opened_at is None:
        edition.opened_at = datetime.now(UTC)
    return edition


async def load_entries(db: AsyncSession, user_id: UUID, edition: Edition) -> list[Entry]:
    twin = Article.__table__.alias("twin")
    twin_source = Source.__table__.alias("twin_source")
    others = (
        select(func.count(twin.c.source_id.distinct()))
        .join(twin_source, twin_source.c.id == twin.c.source_id)
        .where(
            twin.c.story_id == Article.story_id,
            twin.c.source_id != Article.source_id,
            twin_source.c.is_catalog,
        )
        .correlate(Article)
        .scalar_subquery()
    )
    rows = await db.execute(
        select(EditionItem, Article, Source, others, Reaction.vote, Reaction.reason)
        .join(Article, Article.id == EditionItem.article_id)
        .join(Source, Source.id == Article.source_id)
        .outerjoin(Reaction, and_(Reaction.article_id == Article.id, Reaction.user_id == user_id))
        .where(EditionItem.edition_id == edition.id)
        .order_by(EditionItem.section, EditionItem.position)
    )
    return [Entry(*row) for row in rows.tuples()]


async def ensure_visible(db: AsyncSession, user_id: UUID, article_id: int) -> None:
    followed = exists().where(UserSource.user_id == user_id, UserSource.source_id == Source.id)
    delivered = (
        exists()
        .where(EditionItem.article_id == Article.id, Edition.user_id == user_id)
        .where(Edition.id == EditionItem.edition_id)
    )
    statement = (
        select(Article.id)
        .join(Source, Source.id == Article.source_id)
        .where(Article.id == article_id, or_(Source.is_catalog, followed, delivered))
    )
    if await db.scalar(statement) is None:
        raise ArticleNotFoundError(f"article {article_id} is not available")


async def set_reaction(
    db: AsyncSession, user_id: UUID, article_id: int, vote: Vote, reason: DownReason | None
) -> None:
    await ensure_visible(db, user_id, article_id)
    values = {"vote": vote, "reason": reason if vote is Vote.DOWN else None, "updated_at": func.now()}
    await db.execute(
        insert(Reaction)
        .values(user_id=user_id, article_id=article_id, **values)
        .on_conflict_do_update(index_elements=[Reaction.user_id, Reaction.article_id], set_=values)
    )


async def load_reactions(db: AsyncSession, user_id: UUID, article_ids: Sequence[int]) -> dict[int, Reaction]:
    statement = select(Reaction).where(Reaction.user_id == user_id, Reaction.article_id.in_(article_ids))
    return {reaction.article_id: reaction for reaction in await db.scalars(statement)}


async def remove_reaction(db: AsyncSession, user_id: UUID, article_id: int) -> None:
    reaction = await db.get(Reaction, (user_id, article_id))
    if reaction:
        await db.delete(reaction)


async def record_click(db: AsyncSession, user_id: UUID, article_id: int) -> None:
    await ensure_visible(db, user_id, article_id)
    statement = insert(LinkClick).values(user_id=user_id, article_id=article_id)
    await db.execute(statement.on_conflict_do_nothing())
