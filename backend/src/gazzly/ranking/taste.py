import hashlib
import logging
import re
from collections import defaultdict
from datetime import UTC, datetime
from uuid import UUID

import numpy as np
from sqlalchemy import ColumnElement, delete, exists, func, select, true, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from gazzly.db import SessionFactory
from gazzly.exceptions import CodexError, EmbeddingError
from gazzly.llm.codex import LanguageModel
from gazzly.llm.embeddings import Embedder
from gazzly.llm.prompts import LearnedTaste, Topic, TopicPlan, taste_prompt, topics_prompt
from gazzly.models import Article, DownReason, LinkClick, Profile, ProfileTopic, Reaction, Vote
from gazzly.ranking.scoring import Signal, Taste

MIN_NEW_REACTIONS = 3
MAX_TAUGHT_REACTIONS = 80
MAX_PHRASES = 12
MAX_TOPICS = 12
NEGATION = re.compile(r"\b(?:не|нет|кроме|без|not|no|never|except|without)\b", re.IGNORECASE)
TOPIC_INSTRUCTION = (
    "Instruct: Given a topic that a reader follows, retrieve news articles about this topic\nQuery: "
)
SILENT_REASONS = {DownReason.ALREADY_KNOWN, DownReason.WEAK}

logger = logging.getLogger(__name__)


async def load_profile(factory: SessionFactory, user_id: UUID) -> Profile:
    async with factory.begin() as db:
        profile = await db.get(Profile, user_id)
        if profile is None:
            profile = Profile(user_id=user_id, interests="", learned="")
            db.add(profile)
        return profile


def since_reset(profile: Profile, moment: InstrumentedAttribute[datetime]) -> ColumnElement[bool]:
    return moment > profile.forgotten_at if profile.forgotten_at else true()


async def recent_reactions(db: AsyncSession, profile: Profile) -> list[dict[str, str]]:
    user_id = profile.user_id
    reactions = await db.execute(
        select(Article.title, Reaction.vote, Reaction.reason)
        .join(Article, Article.id == Reaction.article_id)
        .where(Reaction.user_id == user_id, since_reset(profile, Reaction.updated_at))
        .order_by(Reaction.updated_at.desc())
        .limit(MAX_TAUGHT_REACTIONS)
    )
    rows = [
        {"headline": title, "reaction": vote.value, **({"reason": reason.value} if reason else {})}
        for title, vote, reason in reactions.tuples()
        if reason not in SILENT_REASONS
    ]
    reacted = exists().where(Reaction.user_id == user_id, Reaction.article_id == LinkClick.article_id)
    clicks = await db.scalars(
        select(Article.title)
        .join(LinkClick, LinkClick.article_id == Article.id)
        .where(LinkClick.user_id == user_id, ~reacted, since_reset(profile, LinkClick.clicked_at))
        .order_by(LinkClick.clicked_at.desc())
        .limit(MAX_TAUGHT_REACTIONS // 2)
    )
    return rows + [{"headline": title, "reaction": "opened"} for title in clicks]


def describe(taste: LearnedTaste) -> str:
    groups = (("Нравится", taste.likes), ("Не нравится", taste.dislikes))
    lines = []
    for label, phrases in groups:
        useful = [" ".join(phrase.split()) for phrase in phrases if phrase.strip()][:MAX_PHRASES]
        if useful:
            lines.append(f"{label}: {'; '.join(useful)}")
    return "\n".join(lines)


async def learn(factory: SessionFactory, model: LanguageModel, profile: Profile) -> Profile:
    started = datetime.now(UTC)
    async with factory() as db:
        fresh = select(func.count()).where(Reaction.user_id == profile.user_id)
        if profile.learned_at:
            fresh = fresh.where(Reaction.updated_at > profile.learned_at)
        if (await db.scalar(fresh) or 0) < MIN_NEW_REACTIONS:
            return profile
        reactions = await recent_reactions(db, profile)
    if not reactions:
        return profile
    reader = {"interests": profile.interests, "learned": profile.learned}
    try:
        taste = await model.ask(taste_prompt(reader, reactions), LearnedTaste)
    except CodexError as err:
        logger.warning("The profile was not updated: %s", err)
        return profile
    values = {"learned": describe(taste), "learned_at": started}
    async with factory.begin() as db:
        await db.execute(
            update(Profile)
            .where(
                Profile.user_id == profile.user_id,
                Profile.interests == profile.interests,
                Profile.learned == profile.learned,
                Profile.forgotten_at.is_not_distinct_from(profile.forgotten_at),
            )
            .values(values)
        )
    return await load_profile(factory, profile.user_id)


def topics_key(profile: Profile, embedding_model: str) -> str:
    likes = [line for line in profile.learned.splitlines() if line.startswith("Нравится")]
    return hashlib.sha256("\n".join([embedding_model, profile.interests, *likes]).encode()).hexdigest()


def split_interests(interests: str) -> list[Topic]:
    phrases = []
    for sentence in re.split(r"[.!?\n]+", interests):
        wanted = NEGATION.split(sentence, maxsplit=1)
        parts = re.split(r"[,;]", wanted[0])
        phrases += [part.strip() for part in (parts if len(wanted) == 1 else parts[:-1])]
    return [Topic(russian=phrase, english=phrase) for phrase in phrases if len(phrase) > 1][:MAX_TOPICS]


async def prepare_topics(
    factory: SessionFactory, model: LanguageModel, embedder: Embedder, profile: Profile
) -> None:
    key = topics_key(profile, embedder.model)
    if profile.topics_key == key or not (profile.interests or profile.learned):
        return
    try:
        reader = {"interests": profile.interests, "learned": profile.learned}
        topics = (await model.ask(topics_prompt(reader), TopicPlan)).topics[:MAX_TOPICS]
        is_final = bool(topics)
    except CodexError as err:
        logger.warning("Topics are taken from the reader's own words: %s", err)
        topics, is_final = [], False
    topics = topics or split_interests(profile.interests)
    if not topics:
        return
    rows = [
        (language, position, text)
        for position, topic in enumerate(topics)
        for language, text in (("ru", topic.russian), ("en", topic.english))
    ]
    try:
        vectors = await embedder.embed([f"{TOPIC_INSTRUCTION}{text}" for _, _, text in rows])
    except EmbeddingError as err:
        logger.warning("Topics keep their previous vectors: %s", err)
        return
    async with factory.begin() as db:
        await db.execute(delete(ProfileTopic).where(ProfileTopic.user_id == profile.user_id))
        for (language, position, text), vector in zip(rows, vectors, strict=True):
            db.add(
                ProfileTopic(
                    user_id=profile.user_id, language=language, position=position, text=text, embedding=vector
                )
            )
        await db.execute(
            update(Profile)
            .where(Profile.user_id == profile.user_id)
            .values(topics_key=key if is_final else None)
        )


async def load_taste(factory: SessionFactory, profile: Profile, embedding_model: str) -> Taste:
    usable = (Article.embedding.is_not(None), Article.embedding_model == embedding_model)
    columns = (Article.embedding, Article.source_id)
    async with factory() as db:
        reactions = await db.execute(
            select(*columns, Reaction.vote, Reaction.reason, Reaction.updated_at)
            .join(Reaction, Reaction.article_id == Article.id)
            .where(Reaction.user_id == profile.user_id, since_reset(profile, Reaction.updated_at), *usable)
        )
        reacted = exists().where(
            Reaction.user_id == profile.user_id, Reaction.article_id == LinkClick.article_id
        )
        clicks = await db.execute(
            select(*columns, LinkClick.clicked_at)
            .join(LinkClick, LinkClick.article_id == Article.id)
            .where(
                LinkClick.user_id == profile.user_id,
                ~reacted,
                since_reset(profile, LinkClick.clicked_at),
                *usable,
            )
        )
        signals = [
            Signal(np.array(vector, dtype=np.float32), source_id, vote, reason, moment)
            for vector, source_id, vote, reason, moment in reactions.tuples()
        ] + [
            Signal(np.array(vector, dtype=np.float32), source_id, Vote.UP, None, moment, is_click=True)
            for vector, source_id, moment in clicks.tuples()
        ]
    async with factory() as db:
        topics = await db.scalars(
            select(ProfileTopic)
            .where(ProfileTopic.user_id == profile.user_id)
            .order_by(ProfileTopic.position)
        )
        grouped: defaultdict[str, list[list[float]]] = defaultdict(list)
        for topic in topics:
            grouped[topic.language].append(topic.embedding)
    matrices = {language: np.array(rows, dtype=np.float32) for language, rows in grouped.items()}
    return Taste(matrices, signals)
