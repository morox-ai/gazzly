from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID

import numpy as np
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from gazzly.models import Article, Edition, EditionItem, Source, UserSource
from gazzly.ranking.scoring import Candidate

MAX_AGE = timedelta(hours=48)
FIRST_WINDOW = timedelta(hours=24)
OVERLAP = timedelta(minutes=15)


@dataclass(frozen=True, slots=True)
class Window:
    since: datetime
    until: datetime
    is_first: bool

    def includes(self, arrived_at: InstrumentedAttribute[Any]) -> ColumnElement[bool]:
        recent = Article.published_at.between(self.until - MAX_AGE, self.until)
        return recent & (Article.published_at > self.since if self.is_first else arrived_at > self.since)


async def load_window(db: AsyncSession, user_id: UUID, day: date, now: datetime) -> Window:
    earlier = (Edition.user_id == user_id, Edition.date < day)
    previous = await db.scalar(select(func.max(Edition.covers_until)).where(*earlier))
    if previous is None:
        return Window(now - FIRST_WINDOW, now, is_first=True)
    return Window(max(previous - OVERLAP, now - MAX_AGE), now, is_first=False)


async def load_candidates(
    db: AsyncSession,
    user_id: UUID,
    day: date,
    window: Window,
    embedding_model: str,
    taken_stories: Collection[int],
) -> list[Candidate]:
    followed = select(UserSource.source_id).where(UserSource.user_id == user_id)
    shown = (
        select(Article.story_id)
        .join(EditionItem, EditionItem.article_id == Article.id)
        .join(Edition, Edition.id == EditionItem.edition_id)
        .where(Edition.user_id == user_id, Edition.date < day, Article.story_id.is_not(None))
    )
    coverage = (
        select(Article.story_id, func.count(Article.source_id.distinct()).label("sources"))
        .join(Source, Source.id == Article.source_id)
        .where(Source.is_catalog, Article.story_id.is_not(None))
        .group_by(Article.story_id)
        .subquery()
    )
    text_length = func.greatest(func.length(Article.excerpt), func.coalesce(func.length(Article.text), 0))
    rows = await db.execute(
        select(
            Article.id,
            coverage.c.story_id,
            Article.source_id,
            Article.embedding,
            Article.published_at,
            coverage.c.sources,
            text_length,
            Article.lang,
        )
        .join(Source, Source.id == Article.source_id)
        .join(coverage, coverage.c.story_id == Article.story_id)
        .where(
            Source.is_catalog,
            Article.source_id.not_in(followed),
            Article.story_id.not_in(shown),
            Article.story_id.not_in(taken_stories),
            Article.embedding.is_not(None),
            Article.embedding_model == embedding_model,
            window.includes(Article.ready_at),
        )
    )
    return [
        Candidate(
            article_id=article_id,
            story_id=story_id,
            source_id=source_id,
            vector=np.array(vector, dtype=np.float32),
            published_at=published_at,
            language=language,
            coverage=sources,
            text_length=length or 0,
        )
        for article_id, story_id, source_id, vector, published_at, sources, length, language in rows.tuples()
        if published_at is not None
    ]


async def load_own_articles(db: AsyncSession, user_id: UUID, day: date, window: Window) -> Sequence[Article]:
    already = (
        select(EditionItem.article_id)
        .join(Edition, Edition.id == EditionItem.edition_id)
        .where(Edition.user_id == user_id, Edition.date < day)
    )
    statement = (
        select(Article)
        .join(UserSource, UserSource.source_id == Article.source_id)
        .where(UserSource.user_id == user_id, Article.id.not_in(already), window.includes(Article.fetched_at))
        .order_by(UserSource.created_at, UserSource.source_id, Article.published_at.desc(), Article.id)
    )
    return (await db.scalars(statement)).all()


async def load_articles(db: AsyncSession, ids: Sequence[int]) -> Mapping[int, tuple[Article, str]]:
    rows = await db.execute(
        select(Article, Source.title).join(Source, Source.id == Article.source_id).where(Article.id.in_(ids))
    )
    return {article.id: (article, source) for article, source in rows.tuples()}
