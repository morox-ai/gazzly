import logging
import random
from collections import Counter
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import ColumnElement, delete, func, select, text

from gazzly.db import SessionFactory
from gazzly.editions.material import Window, load_articles, load_candidates, load_own_articles, load_window
from gazzly.editions.schedule import Slot
from gazzly.editions.summaries import summarize
from gazzly.exceptions import CodexError, EditionPostponedError, NoNewsError
from gazzly.llm.codex import LanguageModel
from gazzly.llm.embeddings import Embedder
from gazzly.llm.prompts import EventGroups, Fit, Ratings, events_prompt, rating_prompt
from gazzly.models import Article, Edition, EditionItem, Profile, Section
from gazzly.ranking.scoring import Candidate, best_per_story, major_events, score_candidates, shortlist
from gazzly.ranking.selection import Judgement, Selected, contenders, select_main
from gazzly.ranking.taste import learn, load_profile, load_taste, prepare_topics

EXPLORERS = 10
EXCERPT_LENGTH = 300
MIN_RATED_SHARE = 0.8
MAX_UNTOLD_SHARE = 0.5
TOLERATED_UNTOLD = 2
SUMMARIES_PER_SITE = 10
MAX_OWN_SUMMARIES = 60

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class EditionReport:
    main: int
    own: int
    considered: int


@asynccontextmanager
async def edition_lock(factory: SessionFactory, user_id: UUID) -> AsyncGenerator[bool]:
    async with factory.begin() as db:
        statement = text("select pg_try_advisory_xact_lock(hashtextextended(:key, 0))")
        yield bool(await db.scalar(statement, {"key": f"edition:{user_id}"}))


def same_edition(user_id: UUID, slot: Slot) -> tuple[ColumnElement[bool], ColumnElement[bool]]:
    return Edition.user_id == user_id, Edition.date == slot.date


def pick_for_rating(ranked: Sequence[Candidate], seed: str) -> list[Candidate]:
    closest = shortlist(ranked)
    taken = {candidate.article_id for candidate in closest}
    events = [candidate for candidate in major_events(ranked) if candidate.article_id not in taken]
    chosen = [*closest, *events]
    taken |= {candidate.article_id for candidate in events}
    rest = [candidate for candidate in ranked if candidate.article_id not in taken]
    explorers = random.Random(seed).sample(rest, min(EXPLORERS, len(rest)))
    return [*chosen, *explorers]


async def describe(
    factory: SessionFactory, candidates: Sequence[Candidate]
) -> tuple[dict[int, int], list[dict[str, object]]]:
    async with factory() as db:
        articles = await load_articles(db, [candidate.article_id for candidate in candidates])
    numbered = dict(enumerate((candidate.article_id for candidate in candidates), start=1))
    rows: list[dict[str, object]] = []
    for number, article_id in numbered.items():
        article, source = articles[article_id]
        excerpt = (article.excerpt or article.text or "")[:EXCERPT_LENGTH]
        rows.append({"id": number, "source": source, "headline": article.title, "excerpt": excerpt})
    return numbered, rows


async def rate(
    factory: SessionFactory, model: LanguageModel, profile: Profile, candidates: Sequence[Candidate]
) -> dict[int, Judgement]:
    numbered, rows = await describe(factory, candidates)
    reader = {"interests": profile.interests, "learned": profile.learned}
    answer = await model.ask(rating_prompt(reader, rows), Ratings)
    judgements = {
        numbered[row.id]: Judgement(min(max(row.score, 0), 100), row.fit is Fit.ADJACENT)
        for row in answer.ratings
        if row.id in numbered
    }
    if len(judgements) < MIN_RATED_SHARE * len(candidates):
        raise CodexError(f"only {len(judgements)} of {len(candidates)} articles were rated")
    return judgements


def join_groups(groups: Sequence[Sequence[int]]) -> list[set[int]]:
    joined: list[set[int]] = []
    for group in groups:
        members = set(group)
        separate = []
        for event in joined:
            if event & members:
                members |= event
            else:
                separate.append(event)
        joined = [*separate, members] if members else separate
    return joined


async def mark_repeats(
    factory: SessionFactory,
    model: LanguageModel,
    candidates: Sequence[Candidate],
    judgements: dict[int, Judgement],
) -> None:
    finalists = contenders(candidates, judgements)
    if not finalists:
        return
    numbered, rows = await describe(factory, finalists)
    try:
        answer = await model.ask(events_prompt(rows), EventGroups)
    except CodexError as err:
        logger.warning("Repeated news may remain in the edition: %s", err)
        return
    groups = [[numbered[number] for number in group.ids if number in numbered] for group in answer.groups]
    for event in join_groups(groups):
        for article_id in event:
            judgements[article_id] = replace(judgements[article_id], same_event_as=min(event))


async def choose(
    factory: SessionFactory, model: LanguageModel, profile: Profile, ranked: Sequence[Candidate], seed: str
) -> list[Selected]:
    if not ranked:
        return []
    finalists = pick_for_rating(ranked, seed)
    judgements = await rate(factory, model, profile, finalists)
    await mark_repeats(factory, model, finalists, judgements)
    for candidate in finalists:
        if judgement := judgements.get(candidate.article_id):
            candidate.features["model"] = float(judgement.score)
    return select_main(finalists, judgements)


def own_for_summary(articles: Sequence[Article]) -> list[Article]:
    per_site: Counter[int] = Counter()
    chosen = []
    for article in articles:
        per_site[article.source_id] += 1
        if per_site[article.source_id] <= SUMMARIES_PER_SITE:
            chosen.append(article)
    return chosen[:MAX_OWN_SUMMARIES]


async def tell(
    factory: SessionFactory, model: LanguageModel, main: Sequence[Selected], own: Sequence[Article]
) -> None:
    ids = [item.candidate.article_id for item in main]
    async with factory() as db:
        chosen = await load_articles(db, ids)
    await summarize(factory, model, [*(chosen[number][0] for number in ids), *own_for_summary(own)])
    async with factory() as db:
        told = await db.scalar(select(func.count(Article.summary)).where(Article.id.in_(ids))) or 0
    if len(ids) - told > max(len(ids) * MAX_UNTOLD_SHARE, TOLERATED_UNTOLD):
        raise CodexError(f"only {told} of {len(ids)} summaries are usable")


async def save(
    factory: SessionFactory,
    user_id: UUID,
    slot: Slot,
    window: Window,
    main: Sequence[Selected],
    own: Sequence[Article],
) -> None:
    async with factory.begin() as db:
        published = await db.scalar(select(Edition.publish_at).where(*same_edition(user_id, slot)))
        await db.execute(delete(Edition).where(*same_edition(user_id, slot)))
        edition = Edition(
            user_id=user_id,
            date=slot.date,
            publish_at=min(published or slot.publish_at, slot.publish_at),
            covers_until=window.until,
        )
        db.add(edition)
        await db.flush()
        for position, item in enumerate(main, start=1):
            db.add(
                EditionItem(
                    edition_id=edition.id,
                    article_id=item.candidate.article_id,
                    section=Section.MAIN,
                    position=position,
                    score=item.score,
                    is_exploration=item.is_exploration,
                    features={**item.candidate.features, "preliminary": item.candidate.preliminary},
                )
            )
        for position, article in enumerate(own, start=1):
            db.add(
                EditionItem(
                    edition_id=edition.id,
                    article_id=article.id,
                    section=Section.OWN,
                    position=position,
                    score=0,
                    features={},
                )
            )


async def build_edition(
    factory: SessionFactory,
    model: LanguageModel,
    embedder: Embedder,
    user_id: UUID,
    slot: Slot,
    rebuild: bool = False,
) -> EditionReport | None:
    async with edition_lock(factory, user_id) as acquired:
        if not acquired:
            return None
        async with factory() as db:
            existing = await db.scalar(select(Edition).where(*same_edition(user_id, slot)))
        if existing and not rebuild:
            return None
        profile = await learn(factory, model, await load_profile(factory, user_id))
        await prepare_topics(factory, model, embedder, profile)
        taste = await load_taste(factory, profile, embedder.model)
        now = datetime.now(UTC)
        async with factory() as db:
            window = await load_window(db, user_id, slot.date, now)
            own = await load_own_articles(db, user_id, slot.date, window)
            taken = {article.story_id for article in own if article.story_id}
            candidates = await load_candidates(db, user_id, slot.date, window, embedder.model, taken)
        if not candidates and not own:
            raise NoNewsError("there are no processed news yet")
        ranked = best_per_story(score_candidates(candidates, taste, now))
        try:
            main = await choose(factory, model, profile, ranked, f"{user_id}:{slot.date}")
            await tell(factory, model, main, own)
        except CodexError as err:
            raise EditionPostponedError(str(err)) from err
        await save(factory, user_id, slot, window, main, own)
        return EditionReport(len(main), len(own), len(ranked))
