from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import numpy as np
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from gazzly.models import Article, Source

SAMPLE_SIZE = 15
POOL_SIZE = 400


def spread(vectors: np.ndarray, size: int) -> list[int]:
    if not len(vectors):
        return []
    chosen = [int(np.argmax(vectors @ vectors.mean(axis=0)))]
    closest = vectors @ vectors[chosen[0]]
    while len(chosen) < min(size, len(vectors)):
        closest[chosen] = np.inf
        chosen.append(int(np.argmin(closest)))
        closest = np.maximum(closest, vectors @ vectors[chosen[-1]])
    return chosen


async def sample_articles(db: AsyncSession) -> Sequence[tuple[Article, Source]]:
    one_per_story = (
        select(Article.id)
        .join(Source, Source.id == Article.source_id)
        .where(
            Source.is_catalog,
            Article.embedding.is_not(None),
            Article.published_at >= datetime.now(UTC) - timedelta(hours=48),
        )
        .distinct(Article.story_id)
        .order_by(Article.story_id, Article.id)
    )
    newest = (
        select(Article, Source)
        .join(Source, Source.id == Article.source_id)
        .where(Article.id.in_(one_per_story))
        .order_by(Article.published_at.desc())
        .limit(POOL_SIZE)
    )
    rows = (await db.execute(newest)).tuples().all()
    vectors = np.array([article.embedding for article, _ in rows], dtype=np.float32)
    return [rows[index] for index in spread(vectors, SAMPLE_SIZE)]
