from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import case, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from gazzly.db import SessionFactory
from gazzly.exceptions import EmbeddingError, RejectedInputError
from gazzly.llm.embeddings import Embedder
from gazzly.models import AWAITS_EMBEDDING, Article, Story

STORY_WINDOW = timedelta(hours=48)
BATCH = 64
EMBEDDED_LENGTH = 1500


def embedding_input(article: Article) -> str:
    body = article.excerpt or (article.text or "")
    return f"{article.title}\n{body}"[:EMBEDDED_LENGTH].strip()


@dataclass(slots=True)
class EmbeddingOutcome:
    vectors: dict[int, list[float]] = field(default_factory=dict)
    rejected: dict[int, str] = field(default_factory=dict)


async def embed_batch(embedder: Embedder, articles: Sequence[Article], outcome: EmbeddingOutcome) -> None:
    try:
        vectors = await embedder.embed([embedding_input(article) for article in articles])
    except RejectedInputError as err:
        if len(articles) == 1:
            outcome.rejected[articles[0].id] = str(err)
            return
        middle = len(articles) // 2
        await embed_batch(embedder, articles[:middle], outcome)
        await embed_batch(embedder, articles[middle:], outcome)
        return
    outcome.vectors |= {article.id: vector for article, vector in zip(articles, vectors, strict=True)}


async def save_outcome(factory: SessionFactory, outcome: EmbeddingOutcome, model: str) -> None:
    if not outcome.vectors:
        return
    async with factory.begin() as db:
        for article_id, vector in outcome.vectors.items():
            values = {"embedding": vector, "embedding_model": model}
            await db.execute(update(Article).where(Article.id == article_id).values(values))
        for article_id, error in outcome.rejected.items():
            await db.execute(update(Article).where(Article.id == article_id).values(embedding_error=error))


async def embed_pending(factory: SessionFactory, embedder: Embedder) -> int:
    done = 0
    pending = select(Article).where(text(AWAITS_EMBEDDING)).order_by(Article.id).limit(BATCH)
    while True:
        async with factory() as db:
            articles = (await db.scalars(pending)).all()
        if not articles:
            return done
        outcome = EmbeddingOutcome()
        try:
            await embed_batch(embedder, articles, outcome)
        finally:
            await save_outcome(factory, outcome, embedder.model)
        if not outcome.vectors:
            raise EmbeddingError(f"every text was rejected: {next(iter(outcome.rejected.values()))}")
        done += len(outcome.vectors)


@dataclass(frozen=True, slots=True)
class StoryThresholds:
    same_language: float
    translated: float


async def find_story(
    db: AsyncSession, article: Article, moment: datetime, thresholds: StoryThresholds
) -> int | None:
    similarity = 1 - Article.embedding.cosine_distance(article.embedding)
    threshold = case((Article.lang == article.lang, thresholds.same_language), else_=thresholds.translated)
    statement = (
        select(Article.story_id)
        .where(
            Article.story_id.is_not(None),
            Article.embedding_model == article.embedding_model,
            Article.published_at.between(moment - STORY_WINDOW, moment + STORY_WINDOW),
            similarity >= threshold,
        )
        .order_by((similarity - threshold).desc())
        .limit(1)
    )
    return await db.scalar(statement)


async def assign_stories(factory: SessionFactory, thresholds: StoryThresholds) -> int:
    async with factory.begin() as db:
        pending = (
            await db.scalars(
                select(Article)
                .where(Article.story_id.is_(None), Article.embedding.is_not(None))
                .order_by(Article.published_at, Article.id)
            )
        ).all()
        for article in pending:
            moment = article.published_at or article.fetched_at
            story_id = await find_story(db, article, moment, thresholds)
            if story_id is None:
                story = Story()
                db.add(story)
                await db.flush()
                story_id = story.id
            await db.execute(
                update(Article).where(Article.id == article.id).values(story_id=story_id, ready_at=func.now())
            )
        return len(pending)
