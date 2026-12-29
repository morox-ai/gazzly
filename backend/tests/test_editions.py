import json
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import numpy as np
import pytest
from conftest import Authenticate
from litestar import Litestar
from litestar.testing import AsyncTestClient
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from gazzly.db import SessionFactory
from gazzly.editions.builder import EditionReport, build_edition
from gazzly.editions.planner import Planner
from gazzly.editions.schedule import Slot
from gazzly.exceptions import CodexError, EditionPostponedError
from gazzly.llm.prompts import (
    EventGroup,
    EventGroups,
    Fit,
    LearnedTaste,
    Rating,
    Ratings,
    Summaries,
    Summary,
    Topic,
    TopicPlan,
)
from gazzly.models import (
    EMBEDDING_DIMENSIONS,
    Article,
    Edition,
    EditionItem,
    Profile,
    ProfileTopic,
    Reaction,
    Source,
    SourceKind,
    Story,
    User,
    UserSource,
    Vote,
)

Client = AsyncTestClient[Litestar]
NOW = datetime.now(UTC)
SLOT = Slot(NOW.date(), NOW - timedelta(minutes=1))


def axis(number: int) -> list[float]:
    vector = np.zeros(EMBEDDING_DIMENSIONS)
    vector[number] = 1
    return vector.tolist()


class FakeEmbedder:
    model = "fake"

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [axis(0) for _ in texts]


class FakeModel:
    def __init__(self, scores: dict[str, int] | None = None, broken: bool = False) -> None:
        self.scores = scores or {}
        self.broken = broken
        self.asked: list[tuple[str, dict[str, Any]]] = []

    async def ask[T: BaseModel](self, prompt: str, answer: type[T]) -> T:
        data = json.loads(prompt.split("<data>\n")[1].split("\n</data>")[0])
        self.asked.append((answer.__name__, data))
        if self.broken:
            raise CodexError("usage limit reached")
        return answer.model_validate(self._answer(answer, data).model_dump())

    def _answer(self, answer: type[BaseModel], data: dict[str, Any]) -> BaseModel:
        if answer is Ratings:
            scores = {row["id"]: self.scores.get(row["headline"], 0) for row in data["articles"]}
            return Ratings(
                ratings=[
                    Rating(id=number, score=score, fit=Fit.CORE if score >= 60 else Fit.OFF)
                    for number, score in scores.items()
                ]
            )
        if answer is Summaries:
            return Summaries(
                summaries=[
                    Summary(id=row["id"], summary=f"{row['headline']} explained in one complete sentence.")
                    for row in data["articles"]
                ]
            )
        if answer is EventGroups:
            same = [row["id"] for row in data["articles"] if "truce" in row["headline"].lower()]
            return EventGroups(groups=[EventGroup(event="truce", ids=same)] if len(same) > 1 else [])
        if answer is TopicPlan:
            return TopicPlan(topics=[Topic(russian="космос", english="space")])
        return LearnedTaste(likes=["запуски ракет"], dislikes=["футбол"])


type AddUser = Callable[[str, str], Awaitable[UUID]]
type AddArticle = Callable[..., Awaitable[int]]


@pytest.fixture
def add_user(session_factory: SessionFactory) -> AddUser:
    async def add(name: str, interests: str) -> UUID:
        async with session_factory.begin() as db:
            user = await db.scalar(select(User).where(User.google_sub == name))
            if user is None:
                user = User(google_sub=name, email=f"{name}@example.com", name=name)
                db.add(user)
                await db.flush()
            db.add(Profile(user_id=user.id, interests=interests))
            return user.id

    return add


@pytest.fixture
def add_article(session_factory: SessionFactory) -> AddArticle:
    async def add(
        title: str,
        topic: int,
        site: str = "main",
        catalog: bool = True,
        age: int = 1,
        story: int | None = None,
    ) -> int:
        async with session_factory.begin() as db:
            source = await db.scalar(select(Source).where(Source.key == site))
            if source is None:
                source = Source(
                    kind=SourceKind.RSS, key=site, url=site, site=site, title=site, is_catalog=catalog
                )
                db.add(source)
            if story is None:
                fresh = Story()
                db.add(fresh)
                await db.flush()
                story = fresh.id
            await db.flush()
            article = Article(
                source_id=source.id,
                story_id=story,
                url=f"https://{site}/{title}",
                canonical_url=f"https://{site}/{title}",
                title=title,
                excerpt="A useful description of the event. " * 10,
                lang="en",
                published_at=datetime.now(UTC) - timedelta(hours=age),
                ready_at=datetime.now(UTC),
                embedding=axis(topic),
                embedding_model="fake",
            )
            db.add(article)
            await db.flush()
            return article.id

    return add


async def build(
    factory: SessionFactory, model: FakeModel, user_id: UUID, slot: Slot = SLOT, **options: bool
) -> EditionReport | None:
    return await build_edition(factory, model, FakeEmbedder(), user_id, slot, **options)


async def titles(db: AsyncSession, section: str = "main") -> list[str]:
    statement = (
        select(Article.title)
        .join(EditionItem, EditionItem.article_id == Article.id)
        .where(EditionItem.section == section)
        .order_by(EditionItem.edition_id, EditionItem.position)
    )
    return list(await db.scalars(statement))


async def test_edition_contains_relevant_news_with_summaries(
    session_factory: SessionFactory, db: AsyncSession, add_user: AddUser, add_article: AddArticle
) -> None:
    user = await add_user("anna", "космос")
    for number, title in enumerate(("Rocket", "Football", "Court")):
        await add_article(title, number)
    report = await build(session_factory, FakeModel({"Rocket": 95, "Court": 80}), user)
    assert report == EditionReport(main=2, own=0, considered=3)
    assert await titles(db) == ["Rocket", "Court"]
    summary = await db.scalar(select(Article.summary).where(Article.title == "Rocket"))
    assert summary == "Rocket explained in one complete sentence."
    assert await db.scalar(select(Article.summary).where(Article.title == "Football")) is None


async def test_edition_is_built_once_and_shown_news_do_not_return(
    session_factory: SessionFactory, db: AsyncSession, add_user: AddUser, add_article: AddArticle
) -> None:
    user = await add_user("anna", "космос")
    article = await add_article("Rocket", 0)
    story = await db.scalar(select(Article.story_id).where(Article.id == article))
    model = FakeModel({"Rocket": 95, "Rocket again": 95, "Probe": 90})
    assert await build(session_factory, model, user)
    assert await build(session_factory, model, user) is None
    await add_article("Rocket again", 0, site="other", story=story)
    await add_article("Probe", 5)
    tomorrow = Slot(SLOT.date + timedelta(days=1), SLOT.publish_at)
    await build(session_factory, model, user, tomorrow)
    assert await titles(db) == ["Rocket", "Probe"]


class SilentWriter(FakeModel):
    async def ask[T: BaseModel](self, prompt: str, answer: type[T]) -> T:
        if answer is Summaries:
            raise CodexError("usage limit reached")
        return await super().ask(prompt, answer)


@pytest.mark.parametrize("model", [FakeModel(broken=True), SilentWriter({"Rocket": 95})])
async def test_edition_waits_for_the_model(
    session_factory: SessionFactory,
    db: AsyncSession,
    add_user: AddUser,
    add_article: AddArticle,
    model: FakeModel,
) -> None:
    user = await add_user("anna", "космос")
    await add_article("Rocket", 0)
    await add_article("Football", 1)
    with pytest.raises(EditionPostponedError):
        await build(session_factory, model, user)
    assert await db.scalar(select(func.count()).select_from(Edition)) == 0
    assert await build(session_factory, FakeModel({"Rocket": 95}), user)
    assert await titles(db) == ["Rocket"]


@pytest.mark.parametrize("step", [LearnedTaste, TopicPlan, EventGroups])
async def test_optional_steps_do_not_stop_the_edition(
    session_factory: SessionFactory,
    db: AsyncSession,
    add_user: AddUser,
    add_article: AddArticle,
    step: type[BaseModel],
) -> None:
    class Partial(FakeModel):
        async def ask[T: BaseModel](self, prompt: str, answer: type[T]) -> T:
            if answer is step:
                raise CodexError("no usable answer")
            return await super().ask(prompt, answer)

    user = await add_user("anna", "космос")
    async with session_factory.begin() as own:
        for number in range(3):
            article = await add_article(f"Launch {number}", number)
            own.add(Reaction(user_id=user, article_id=article, vote=Vote.UP))
    report = await build(session_factory, Partial({f"Launch {number}": 95 for number in range(3)}), user)
    assert report == EditionReport(main=3, own=0, considered=3)


async def test_overdue_edition_gives_way_to_the_next_one(
    session_factory: SessionFactory,
    add_user: AddUser,
    add_article: AddArticle,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = await add_user("anna", "космос")
    await add_article("Rocket", 0)
    now = datetime.now(UTC)
    slot = Slot(SLOT.date, now)
    monkeypatch.setattr("gazzly.editions.planner.current_slot", lambda *_: slot)
    planner = Planner(session_factory, FakeModel({"Rocket": 95}), FakeEmbedder())
    assert len(await planner.due(now + timedelta(hours=21))) == 1
    await build(session_factory, FakeModel({"Rocket": 95}), user, Slot(slot.date - timedelta(days=1), now))
    assert len(await planner.due(now + timedelta(hours=19))) == 1
    assert await planner.due(now + timedelta(hours=21)) == []


async def test_missing_news_are_checked_often(session_factory: SessionFactory, add_user: AddUser) -> None:
    user = await add_user("anna", "космос")
    planner = Planner(session_factory, FakeModel(), FakeEmbedder())
    for _ in range(4):
        planner._retry_at.clear()
        assert await planner.build_due() == 0
    [((owner, _), moment)] = planner._retry_at.items()
    assert owner == user
    assert moment <= datetime.now(UTC) + timedelta(minutes=10)


async def test_edition_waits_for_usable_summaries(
    session_factory: SessionFactory, add_user: AddUser, add_article: AddArticle
) -> None:
    user = await add_user("anna", "космос")
    scores = {f"Rocket {number} " * 40: 95 for number in range(3)}
    for number, title in enumerate(scores):
        await add_article(title, number)
    with pytest.raises(EditionPostponedError):
        await build(session_factory, FakeModel(scores), user)


async def test_one_unusable_summary_does_not_stop_the_edition(
    session_factory: SessionFactory, add_user: AddUser, add_article: AddArticle
) -> None:
    user = await add_user("anna", "космос")
    await add_article("Rocket " * 60, 0)
    report = await build(session_factory, FakeModel({"Rocket " * 60: 95}), user)
    assert report == EditionReport(main=1, own=0, considered=1)


async def test_rebuild_keeps_the_earlier_publication(
    session_factory: SessionFactory, db: AsyncSession, add_user: AddUser, add_article: AddArticle
) -> None:
    user = await add_user("anna", "космос")
    await add_article("Rocket", 0)
    model = FakeModel({"Rocket": 95})
    await build(session_factory, model, user)
    await build(session_factory, model, user, Slot(SLOT.date, NOW + timedelta(hours=1)), rebuild=True)
    assert await db.scalar(select(Edition.publish_at)) == SLOT.publish_at


async def test_own_sites_are_shown_in_full_and_apart(
    session_factory: SessionFactory, db: AsyncSession, add_user: AddUser, add_article: AddArticle
) -> None:
    anna, boris = await add_user("anna", "космос"), await add_user("boris", "космос")
    await add_article("Rocket", 0)
    for number in range(12):
        await add_article(f"Post {number:02}", number + 10, site="blog", catalog=False, age=number + 1)
    async with session_factory.begin() as own:
        source = await own.scalar(select(Source.id).where(Source.key == "blog"))
        own.add(UserSource(user_id=anna, source_id=source))
    model = FakeModel({"Rocket": 95})
    report = await build(session_factory, model, anna)
    assert report is not None
    assert (report.main, report.own) == (1, 12)
    assert await titles(db, "own") == [f"Post {number:02}" for number in range(12)]
    assert await db.scalar(select(func.count(Article.summary))) == 11
    other = await build(session_factory, model, boris)
    assert other is not None
    assert (other.main, other.own) == (1, 0)


async def test_reactions_teach_the_profile(
    session_factory: SessionFactory, db: AsyncSession, add_user: AddUser, add_article: AddArticle
) -> None:
    user = await add_user("anna", "космос")
    model = FakeModel()
    async with session_factory.begin() as own:
        for number in range(3):
            article = await add_article(f"Launch {number}", number)
            own.add(Reaction(user_id=user, article_id=article, vote=Vote.UP))
    await build(session_factory, model, user)
    profile = (await db.scalars(select(Profile))).one()
    assert profile.interests == "космос"
    assert profile.learned == "Нравится: запуски ракет\nНе нравится: футбол"
    assert model.asked[0][0] == "LearnedTaste"
    ratings = next(data for name, data in model.asked if name == "Ratings")
    assert ratings["reader"]["learned"] == profile.learned
    await build(session_factory, model, user, rebuild=True)
    assert [name for name, _ in model.asked].count("LearnedTaste") == 1


async def test_planner_builds_only_for_ready_readers(
    session_factory: SessionFactory, db: AsyncSession, add_user: AddUser, add_article: AddArticle
) -> None:
    await add_user("anna", "космос")
    await add_user("boris", "")
    await add_article("Rocket", 0)
    planner = Planner(session_factory, FakeModel({"Rocket": 95}), FakeEmbedder())
    assert await planner.build_due() == 1
    assert await planner.build_due() == 0


async def test_planner_waits_after_a_failure(
    session_factory: SessionFactory, add_user: AddUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    await add_user("anna", "космос")
    calls = 0

    async def explode(*_: object, **__: object) -> None:
        nonlocal calls
        calls += 1
        raise RuntimeError("boom")

    monkeypatch.setattr("gazzly.editions.planner.build_edition", explode)
    planner = Planner(session_factory, FakeModel(), FakeEmbedder())
    assert await planner.build_due() == 0
    assert await planner.build_due() == 0
    assert calls == 1


async def test_reader_sees_edition_after_publication(
    client: Client,
    session_factory: SessionFactory,
    authenticate: Authenticate,
    add_user: AddUser,
    add_article: AddArticle,
) -> None:
    anna, boris = await authenticate("anna"), await authenticate("boris")
    user = await add_user("anna", "космос")
    article = await add_article("Rocket", 0)
    story = await add_article("Same rocket", 0, site="other", story=1)
    await add_article("Private rocket", 0, site="blog", catalog=False, story=1)
    early = Slot(SLOT.date, datetime.now(UTC) + timedelta(hours=1))
    await build(session_factory, FakeModel({"Rocket": 95, "Same rocket": 95}), user, early)
    assert (await client.get("/api/editions/latest", headers=anna)).status_code == 404
    async with session_factory.begin() as own:
        await own.execute(update(Edition).values(publish_at=SLOT.publish_at))
    response = await client.get("/api/editions/latest", headers=anna)
    [shown] = response.json()["stories"]
    assert shown["id"] in {article, story}
    assert (shown["size"], shown["other_sources"], shown["vote"]) == ("lead", 1, None)
    assert (await client.get("/api/editions", headers=anna)).json() == [SLOT.date.isoformat()]
    assert (await client.get(f"/api/editions/{SLOT.date}", headers=anna)).status_code == 200
    assert (await client.get(f"/api/editions/{SLOT.date}", headers=boris)).status_code == 404
    assert (await client.get("/api/editions", headers=boris)).json() == []


async def test_reaction_can_be_set_changed_and_removed(
    client: Client, authenticate: Authenticate, add_article: AddArticle, db: AsyncSession
) -> None:
    anna = await authenticate("anna")
    path = f"/api/articles/{await add_article('Rocket', 0)}"
    first = await client.put(f"{path}/reaction", json={"vote": "down", "reason": "weak"}, headers=anna)
    assert first.status_code == 204
    await client.put(f"{path}/reaction", json={"vote": "up", "reason": "weak"}, headers=anna)
    [(vote, reason)] = (await db.execute(select(Reaction.vote, Reaction.reason))).tuples().all()
    assert (vote, reason) == (Vote.UP, None)
    assert (await client.delete(f"{path}/reaction", headers=anna)).status_code == 204
    assert (await client.delete(f"{path}/reaction", headers=anna)).status_code == 204
    assert (await client.post(f"{path}/click", headers=anna)).status_code == 204
    assert (await client.post(f"{path}/click", headers=anna)).status_code == 204
    assert (await client.put(f"{path}/reaction", json={"vote": "maybe"}, headers=anna)).status_code == 400


async def test_private_and_missing_articles_cannot_be_rated(
    client: Client, authenticate: Authenticate, add_article: AddArticle
) -> None:
    anna = await authenticate("anna")
    private = await add_article("Post", 0, site="blog", catalog=False)
    for number in (private, 424242):
        response = await client.put(f"/api/articles/{number}/reaction", json={"vote": "up"}, headers=anna)
        assert response.status_code == 404
    response = await client.post("/api/articles/99999999999/click", headers=anna)
    assert response.status_code == 400


async def test_profile_is_edited_by_its_owner(
    client: Client, authenticate: Authenticate, session_factory: SessionFactory
) -> None:
    anna, boris = await authenticate("anna"), await authenticate("boris")
    assert (await client.get("/api/profile", headers=anna)).json() == {"interests": "", "learned": ""}
    assert (await client.put("/api/profile", json={"interests": " "}, headers=anna)).status_code == 400
    await client.put("/api/profile", json={"interests": "  космос и право "}, headers=anna)
    async with session_factory.begin() as own:
        await own.execute(update(Profile).values(learned="Нравится: ракеты"))
    changed = await client.put("/api/profile", json={"interests": "космос"}, headers=anna)
    assert changed.json() == {"interests": "космос", "learned": "Нравится: ракеты"}
    assert (await client.delete("/api/profile/learned", headers=anna)).status_code == 204
    assert (await client.get("/api/profile", headers=anna)).json()["learned"] == ""
    assert (await client.get("/api/profile", headers=boris)).json()["interests"] == ""


async def test_timezone_can_be_changed(client: Client, authenticate: Authenticate) -> None:
    anna = await authenticate("anna")
    assert (await client.patch("/api/me", json={"timezone": "Mars/Base"}, headers=anna)).status_code == 400
    await client.patch("/api/me", json={"timezone": "Asia/Tokyo"}, headers=anna)
    assert (await client.get("/api/me", headers=anna)).json()["timezone"] == "Asia/Tokyo"


async def test_onboarding_shows_catalog_news(
    client: Client, authenticate: Authenticate, add_article: AddArticle
) -> None:
    await add_article("Rocket", 0)
    await add_article("Private", 1, site="blog", catalog=False)
    response = await client.get("/api/onboarding", headers=await authenticate("anna"))
    assert [story["text"] for story in response.json()] == ["Rocket"]


async def test_onboarding_remembers_own_reactions(
    client: Client, authenticate: Authenticate, add_article: AddArticle
) -> None:
    rocket = await add_article("Rocket", 0)
    anna, boris = await authenticate("anna"), await authenticate("boris")
    change = {"vote": "down", "reason": "weak"}
    await client.put(f"/api/articles/{rocket}/reaction", json=change, headers=anna)
    [own] = (await client.get("/api/onboarding", headers=anna)).json()
    [other] = (await client.get("/api/onboarding", headers=boris)).json()
    assert (own["vote"], own["reason"]) == ("down", "weak")
    assert (other["vote"], other["reason"]) == (None, None)


async def test_late_article_reaches_the_next_edition(
    session_factory: SessionFactory, db: AsyncSession, add_user: AddUser, add_article: AddArticle
) -> None:
    user = await add_user("anna", "космос")
    await add_article("Filler", 7)
    late = await add_article("Late", 3, age=5)
    async with session_factory.begin() as own:
        await own.execute(
            update(Article)
            .where(Article.id == late)
            .values(embedding=None, fetched_at=NOW - timedelta(hours=5), ready_at=None)
        )
    model = FakeModel({"Late": 90})
    await build(session_factory, model, user)
    assert await titles(db) == []
    async with session_factory.begin() as own:
        await own.execute(
            update(Article).where(Article.id == late).values(embedding=axis(3), ready_at=datetime.now(UTC))
        )
    await build(session_factory, model, user, Slot(SLOT.date + timedelta(days=1), SLOT.publish_at))
    assert await titles(db) == ["Late"]


async def test_failed_rebuild_keeps_the_old_edition(
    session_factory: SessionFactory, db: AsyncSession, add_user: AddUser, add_article: AddArticle
) -> None:
    class Crashing(FakeModel):
        async def ask[T: BaseModel](self, prompt: str, answer: type[T]) -> T:
            raise RuntimeError("killed")

    user = await add_user("anna", "космос")
    await add_article("Rocket", 0)
    await build(session_factory, FakeModel({"Rocket": 95}), user)
    with pytest.raises(RuntimeError):
        await build(session_factory, Crashing(), user, rebuild=True)
    assert await titles(db) == ["Rocket"]
    report = await build(session_factory, FakeModel({"Rocket": 95}), user, rebuild=True)
    assert report is not None
    assert report.main == 1
    assert await db.scalar(select(func.count()).select_from(Edition)) == 1


async def test_story_from_own_site_is_not_repeated(
    session_factory: SessionFactory, db: AsyncSession, add_user: AddUser, add_article: AddArticle
) -> None:
    user = await add_user("anna", "космос")
    article = await add_article("Launch", 0, site="verge")
    story = await db.scalar(select(Article.story_id).where(Article.id == article))
    await add_article("Same launch", 0, site="crunch", story=story)
    async with session_factory.begin() as own:
        source = await own.scalar(select(Source.id).where(Source.key == "verge"))
        own.add(UserSource(user_id=user, source_id=source))
    await build(session_factory, FakeModel({"Same launch": 95}), user)
    assert (await titles(db), await titles(db, "own")) == ([], ["Launch"])


async def test_forgotten_taste_does_not_return(
    client: Client,
    session_factory: SessionFactory,
    db: AsyncSession,
    authenticate: Authenticate,
    add_user: AddUser,
    add_article: AddArticle,
) -> None:
    anna = await authenticate("anna")
    user = await add_user("anna", "космос")
    old = [await add_article(f"Football {number}", number) for number in range(3)]
    for article in old:
        await client.put(f"/api/articles/{article}/reaction", json={"vote": "up"}, headers=anna)
    await client.delete("/api/profile/learned", headers=anna)
    model = FakeModel()
    await build(session_factory, model, user)
    assert "LearnedTaste" not in [name for name, _ in model.asked]
    for number in range(3):
        article = await add_article(f"Rocket {number}", number + 10)
        await client.put(f"/api/articles/{article}/reaction", json={"vote": "up"}, headers=anna)
    await build(session_factory, model, user, rebuild=True)
    taught = next(data for name, data in model.asked if name == "LearnedTaste")
    assert {row["headline"] for row in taught["reactions"]} == {"Rocket 0", "Rocket 1", "Rocket 2"}


async def test_reset_during_learning_is_respected(
    session_factory: SessionFactory, db: AsyncSession, add_user: AddUser, add_article: AddArticle
) -> None:
    user = await add_user("anna", "космос")

    class Interrupted(FakeModel):
        async def ask[T: BaseModel](self, prompt: str, answer: type[T]) -> T:
            if answer is LearnedTaste:
                async with session_factory.begin() as other:
                    await other.execute(update(Profile).values(learned="", forgotten_at=datetime.now(UTC)))
            return await super().ask(prompt, answer)

    async with session_factory.begin() as own:
        for number in range(3):
            article = await add_article(f"Launch {number}", number)
            own.add(Reaction(user_id=user, article_id=article, vote=Vote.UP))
    await build(session_factory, Interrupted(), user)
    assert await db.scalar(select(Profile.learned)) == ""


async def test_topics_are_planned_once_per_change(
    client: Client,
    session_factory: SessionFactory,
    db: AsyncSession,
    authenticate: Authenticate,
    add_user: AddUser,
    add_article: AddArticle,
) -> None:
    anna = await authenticate("anna")
    user = await add_user("anna", "космос")
    await add_article("Rocket", 0)
    model = FakeModel({"Rocket": 95})
    for _ in range(2):
        await build(session_factory, model, user, rebuild=True)
    assert [name for name, _ in model.asked].count("TopicPlan") == 1
    assert (await db.scalars(select(ProfileTopic.text).order_by(ProfileTopic.text))).all() == [
        "space",
        "космос",
    ]
    await client.put("/api/profile", json={"interests": "право"}, headers=anna)
    await build(session_factory, model, user, rebuild=True)
    assert [name for name, _ in model.asked].count("TopicPlan") == 2


async def test_topics_fall_back_to_own_words(
    session_factory: SessionFactory, db: AsyncSession, add_user: AddUser, add_article: AddArticle
) -> None:
    user = await add_user("anna", "Космос, право. Не интересны спорт, криминал.")
    await add_article("Rocket", 0)
    with pytest.raises(EditionPostponedError):
        await build(session_factory, FakeModel(broken=True), user)
    texts = await db.scalars(
        select(ProfileTopic.text).where(ProfileTopic.language == "ru").order_by(ProfileTopic.position)
    )
    assert texts.all() == ["Космос", "право"]
    model = FakeModel()
    await build(session_factory, model, user, rebuild=True)
    assert "TopicPlan" in [name for name, _ in model.asked]


async def test_same_event_in_different_stories_is_shown_once(
    session_factory: SessionFactory, db: AsyncSession, add_user: AddUser, add_article: AddArticle
) -> None:
    user = await add_user("anna", "космос")
    for number, title in enumerate(("Truce holds", "Truce broken", "Rocket"), start=1):
        await add_article(title, number)
    await build(session_factory, FakeModel({"Truce holds": 80, "Truce broken": 90, "Rocket": 70}), user)
    assert await titles(db) == ["Truce broken", "Rocket"]


async def test_late_edition_opens_as_soon_as_it_is_ready(
    client: Client,
    session_factory: SessionFactory,
    authenticate: Authenticate,
    add_user: AddUser,
    add_article: AddArticle,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    anna = await authenticate("anna")
    await add_user("anna", "космос")
    await add_article("Rocket", 0)
    late = Slot(SLOT.date, datetime.now(UTC) - timedelta(hours=2))
    monkeypatch.setattr("gazzly.editions.planner.current_slot", lambda *_: late)
    model = FakeModel({"Rocket": 95}, broken=True)
    planner = Planner(session_factory, model, FakeEmbedder())
    assert await planner.build_due() == 0
    assert (await client.get("/api/editions/latest", headers=anna)).status_code == 404
    model.broken = False
    assert await planner.build_due() == 0
    planner._retry_at.clear()
    assert await planner.build_due() == 1
    assert (await client.get("/api/editions/latest", headers=anna)).status_code == 200


async def test_first_edition_opens_at_once_and_the_next_waits(
    session_factory: SessionFactory,
    db: AsyncSession,
    add_user: AddUser,
    add_article: AddArticle,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await add_user("anna", "космос")
    await add_article("Rocket", 0)
    publish_at = datetime.now(UTC) + timedelta(minutes=50)
    slots = [Slot(SLOT.date, publish_at), Slot(SLOT.date + timedelta(days=1), publish_at)]
    planner = Planner(session_factory, FakeModel({"Rocket": 95, "Probe": 95}), FakeEmbedder())
    monkeypatch.setattr("gazzly.editions.planner.current_slot", lambda *_: slots[0])
    assert await planner.build_due() == 1
    await add_article("Probe", 5)
    monkeypatch.setattr("gazzly.editions.planner.current_slot", lambda *_: slots[1])
    assert await planner.build_due() == 1
    first, second = await db.scalars(select(Edition.publish_at).order_by(Edition.date))
    assert first <= datetime.now(UTC)
    assert second == publish_at


@pytest.mark.parametrize(
    ("scores", "large"),
    [
        ([90] * 30, [1, 4, 7, 10, 13, 16, 19]),
        ([90] * 8, [1, 4]),
        ([90] * 2, [1]),
        ([90, 90, 80, 80, 77, 70, 70, 70], [1]),
        ([90], []),
    ],
)
async def test_large_news_alternate_with_ordinary(
    client: Client,
    session_factory: SessionFactory,
    authenticate: Authenticate,
    add_article: AddArticle,
    scores: list[int],
    large: list[int],
) -> None:
    anna = await authenticate("anna")
    articles = [await add_article(f"News {number}", number) for number in range(len(scores))]
    async with session_factory.begin() as own:
        edition = Edition(
            user_id=await own.scalar(select(User.id)),
            date=SLOT.date,
            publish_at=SLOT.publish_at,
            covers_until=NOW,
        )
        own.add(edition)
        await own.flush()
        for position, (article, score) in enumerate(zip(articles, scores, strict=True), start=1):
            own.add(
                EditionItem(
                    edition_id=edition.id,
                    article_id=article,
                    section="main",
                    position=position,
                    score=score,
                    features={},
                )
            )
    stories = (await client.get("/api/editions/latest", headers=anna)).json()["stories"]
    assert stories[0]["size"] == "lead"
    assert [index for index, story in enumerate(stories) if story["size"] == "large"] == large


async def test_empty_archive_does_not_make_an_empty_edition(
    session_factory: SessionFactory, db: AsyncSession, add_user: AddUser, add_article: AddArticle
) -> None:
    await add_user("anna", "космос")
    assert await Planner(session_factory, FakeModel(), FakeEmbedder()).build_due() == 0
    await add_article("Rocket", 0)
    assert await Planner(session_factory, FakeModel({"Rocket": 95}), FakeEmbedder()).build_due() == 1


async def test_failed_model_keeps_the_existing_edition(
    session_factory: SessionFactory, db: AsyncSession, add_user: AddUser, add_article: AddArticle
) -> None:
    user = await add_user("anna", "космос")
    await add_article("Rocket", 0)
    await add_article("Football", 1)
    await build(session_factory, FakeModel({"Rocket": 95}), user)
    with pytest.raises(EditionPostponedError):
        await build(session_factory, FakeModel(broken=True), user, rebuild=True)
    assert await titles(db) == ["Rocket"]


async def test_moving_west_does_not_bring_an_older_edition(
    session_factory: SessionFactory, add_user: AddUser, add_article: AddArticle
) -> None:
    user = await add_user("anna", "космос")
    await add_article("Rocket", 0)
    planner = Planner(session_factory, FakeModel({"Rocket": 95}), FakeEmbedder())
    async with session_factory.begin() as own:
        await own.execute(update(User).where(User.id == user).values(timezone="Pacific/Kiritimati"))
    assert await planner.build_due() == 1
    async with session_factory.begin() as own:
        await own.execute(update(User).where(User.id == user).values(timezone="Pacific/Pago_Pago"))
    assert await planner.build_due() == 0


async def test_nul_in_interests_is_dropped(client: Client, authenticate: Authenticate) -> None:
    anna = await authenticate("anna")
    response = await client.put("/api/profile", json={"interests": "космос\x00 и право"}, headers=anna)
    assert response.json()["interests"] == "космос и право"
