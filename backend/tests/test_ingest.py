from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import pytest
from conftest import FakeWeb
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from gazzly.db import SessionFactory
from gazzly.exceptions import EmbeddingError, RejectedInputError
from gazzly.ingest.catalog import CATALOG, sync_catalog
from gazzly.ingest.collector import ingest_all
from gazzly.ingest.fetcher import Fetcher
from gazzly.ingest.items import detect_language
from gazzly.ingest.stories import StoryThresholds, assign_stories, embed_pending
from gazzly.models import EMBEDDING_DIMENSIONS, Article, Source, SourceKind, Story
from gazzly.settings import Settings
from gazzly.worker import ingest_lock, run_cycle

THRESHOLDS = StoryThresholds(same_language=0.77, translated=0.675)
LONG = "A long enough description of what has happened today. " * 5


def feed(*entries: tuple[str, str, timedelta]) -> str:
    now = datetime.now(UTC)
    items = "".join(
        f"<item><title>{title}</title><link>{link}</link><description>{LONG}</description>"
        f"<pubDate>{format_datetime(now - age)}</pubDate></item>"
        for title, link, age in entries
    )
    return f'<rss version="2.0"><channel><title>Feed</title>{items}</channel></rss>'


async def add_source(factory: SessionFactory, name: str, kind: SourceKind = SourceKind.RSS) -> str:
    url = f"https://{name}.test/feed"
    async with factory.begin() as db:
        db.add(Source(kind=kind, key=name, url=url, site=f"{name}.test", title=name, is_catalog=True))
    return url


class FakeEmbedder:
    model = "fake"

    def __init__(self, angles: dict[str, float]) -> None:
        self.angles = angles

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            similarity = self.angles[text.split("\n")[0]]
            vectors.append([similarity, (1 - similarity**2) ** 0.5, *[0.0] * (EMBEDDING_DIMENSIONS - 2)])
        return vectors


async def test_new_articles_are_saved_once(
    web: FakeWeb, fetcher: Fetcher, session_factory: SessionFactory, db: AsyncSession
) -> None:
    url = await add_source(session_factory, "one")
    hour = timedelta(hours=1)
    web.add(
        url,
        feed(
            ("Fresh", "https://one.test/a?utm_source=rss", hour),
            ("Same", "https://one.test/a", hour),
            ("Old", "https://one.test/b", timedelta(hours=49)),
            ("From the future", "https://one.test/c", -hour),
        ),
    )
    assert [report.added for report in await ingest_all(session_factory, fetcher)] == [2]
    assert [report.added for report in await ingest_all(session_factory, fetcher)] == [0]
    latest = await db.scalar(select(func.max(Article.published_at)))
    assert latest is not None
    assert latest <= datetime.now(UTC)


async def test_one_broken_source_does_not_stop_others(
    web: FakeWeb, fetcher: Fetcher, session_factory: SessionFactory, db: AsyncSession
) -> None:
    good, bad = await add_source(session_factory, "good"), await add_source(session_factory, "bad")
    web.add(good, feed(("Fine", "https://good.test/a", timedelta())))
    web.add(bad, "<html>maintenance</html>")
    reports = {report.source: report for report in await ingest_all(session_factory, fetcher)}
    assert reports["good"].added == 1
    assert reports["bad"].error
    broken = (await db.scalars(select(Source).where(Source.title == "bad"))).one()
    assert (broken.failures, broken.last_fetched_at) == (1, None)
    web.add(bad, feed(("Back", "https://bad.test/a", timedelta())))
    await ingest_all(session_factory, fetcher)
    await db.refresh(broken)
    assert (broken.failures, broken.last_error) == (0, None)


async def test_unchanged_feed_is_not_downloaded_again(
    web: FakeWeb, fetcher: Fetcher, session_factory: SessionFactory
) -> None:
    url = await add_source(session_factory, "one")
    web.add(url, feed(("Fresh", "https://one.test/a", timedelta())), etag='"v1"')
    await ingest_all(session_factory, fetcher)
    reports = await ingest_all(session_factory, fetcher)
    assert web.requests[-1].headers["if-none-match"] == '"v1"'
    assert (reports[0].added, reports[0].error) == (0, None)


async def test_page_source_starts_from_what_appears_later(
    web: FakeWeb, fetcher: Fetcher, session_factory: SessionFactory, db: AsyncSession
) -> None:
    url = await add_source(session_factory, "lab", SourceKind.HTML)
    links = [f'<a href="/story-number-{n}-here">A long enough headline {n}</a>' for n in range(4)]
    web.add(url, "".join(links[:3]))
    await ingest_all(session_factory, fetcher)
    assert await db.scalar(select(func.count(Article.published_at))) == 0
    web.add(url, "".join(links))
    await ingest_all(session_factory, fetcher)
    dated = (await db.scalars(select(Article.title).where(Article.published_at.is_not(None)))).all()
    assert dated == ["A long enough headline 3"]


async def test_unfollowed_custom_source_is_not_collected(
    fetcher: Fetcher, session_factory: SessionFactory
) -> None:
    async with session_factory.begin() as db:
        db.add(Source(kind=SourceKind.RSS, key="x", url="https://x.test/feed", site="x.test", title="x"))
    assert await ingest_all(session_factory, fetcher) == []


async def test_same_event_becomes_one_story(
    web: FakeWeb, fetcher: Fetcher, session_factory: SessionFactory, db: AsyncSession
) -> None:
    for name in ("one", "two"):
        url = await add_source(session_factory, name)
        web.add(
            url,
            feed(
                (f"Event {name}", f"https://{name}.test/event", timedelta()),
                (f"Other {name}", f"https://{name}.test/other", timedelta()),
            ),
        )
    await ingest_all(session_factory, fetcher)
    embedder = FakeEmbedder({"Event one": 1.0, "Event two": 0.95, "Other one": 0.3, "Other two": -0.6})
    assert await embed_pending(session_factory, embedder) == 4
    assert await assign_stories(session_factory, THRESHOLDS) == 4
    stories = dict((await db.execute(select(Article.title, Article.story_id))).tuples().all())
    assert stories["Event one"] == stories["Event two"]
    assert await db.scalar(select(func.count()).select_from(Story)) == 3
    assert await assign_stories(session_factory, THRESHOLDS) == 0


async def test_failed_embeddings_stay_pending(
    web: FakeWeb, fetcher: Fetcher, session_factory: SessionFactory, db: AsyncSession
) -> None:
    class BrokenEmbedder(FakeEmbedder):
        async def embed(self, texts: Sequence[str]) -> list[list[float]]:
            raise EmbeddingError("no credits")

    url = await add_source(session_factory, "one")
    web.add(url, feed(("Fresh", "https://one.test/a", timedelta())))
    await ingest_all(session_factory, fetcher)
    with pytest.raises(EmbeddingError):
        await embed_pending(session_factory, BrokenEmbedder({}))
    assert await db.scalar(select(func.count(Article.embedding))) == 0
    assert await embed_pending(session_factory, FakeEmbedder({"Fresh": 1.0})) == 1


async def test_catalog_follows_configuration(session_factory: SessionFactory, db: AsyncSession) -> None:
    active = select(func.count()).where(Source.is_catalog)
    async with session_factory.begin() as own:
        await sync_catalog(own)
        await sync_catalog(own)
    assert await db.scalar(active) == len(CATALOG)
    async with session_factory.begin() as own:
        await sync_catalog(own, {"meduza.io"})
    assert await db.scalar(active) == len(CATALOG) - 1


async def test_cycles_do_not_overlap(
    settings: Settings, web: FakeWeb, session_factory: SessionFactory
) -> None:
    async with ingest_lock(session_factory) as acquired:
        assert acquired
        report = await run_cycle(settings, session_factory, web.transport)
    assert report.skipped
    assert web.requests == []


PAGE = f"<html><body><article><p>{LONG}</p><p>{LONG}</p></article></body></html>"


async def test_missing_text_is_loaded_later(
    web: FakeWeb, fetcher: Fetcher, session_factory: SessionFactory, db: AsyncSession
) -> None:
    url = await add_source(session_factory, "one")
    web.add(url, feed(("Fresh", "https://one.test/a", timedelta())).replace(LONG, "Short"), etag='"v1"')
    web.add("https://one.test/a", status=503)
    assert (await ingest_all(session_factory, fetcher))[0].added == 1
    embedder = FakeEmbedder({"Fresh": 1.0})
    assert await embed_pending(session_factory, embedder) == 0
    web.add("https://one.test/a", PAGE)
    await ingest_all(session_factory, fetcher)
    assert "long enough description" in (await db.scalar(select(Article.text)) or "")
    assert await embed_pending(session_factory, embedder) == 1


async def test_missing_text_is_not_awaited_forever(
    web: FakeWeb, fetcher: Fetcher, session_factory: SessionFactory
) -> None:
    url = await add_source(session_factory, "lab", SourceKind.HTML)
    links = [f'<a href="/story-number-{n}-here">A long enough headline {n}</a>' for n in range(4)]
    web.add(url, "".join(links[:3]))
    await ingest_all(session_factory, fetcher)
    web.add(url, "".join(links))
    web.add("https://lab.test/story-number-3-here", status=503)
    assert (await ingest_all(session_factory, fetcher))[0].added == 1
    embedder = FakeEmbedder({"A long enough headline 3": 1.0})
    assert await embed_pending(session_factory, embedder) == 0
    async with session_factory.begin() as own:
        await own.execute(update(Article).values(fetched_at=datetime.now(UTC) - timedelta(hours=4)))
    await ingest_all(session_factory, fetcher)
    assert await embed_pending(session_factory, embedder) == 1


async def test_quiet_feed_is_not_a_failure(
    web: FakeWeb, fetcher: Fetcher, session_factory: SessionFactory
) -> None:
    web.add(await add_source(session_factory, "one"), feed())
    assert (await ingest_all(session_factory, fetcher))[0].error is None


async def test_page_source_after_a_break_does_not_flood_the_feed(
    web: FakeWeb, fetcher: Fetcher, session_factory: SessionFactory, db: AsyncSession
) -> None:
    url = await add_source(session_factory, "lab", SourceKind.HTML)
    links = [f'<a href="/story-number-{n}-here">A long enough headline {n}</a>' for n in range(6)]
    web.add(url, "".join(links[:3]))
    await ingest_all(session_factory, fetcher)
    async with session_factory.begin() as own:
        await own.execute(update(Source).values(last_fetched_at=datetime.now(UTC) - timedelta(days=30)))
    web.add(url, "".join(links))
    await ingest_all(session_factory, fetcher)
    assert await db.scalar(select(func.count(Article.id))) == 6
    assert await db.scalar(select(func.count(Article.published_at))) == 0


async def add_articles(factory: SessionFactory, *entries: tuple[str, timedelta], site: str = "a") -> None:
    async with factory.begin() as db:
        source = Source(
            kind=SourceKind.RSS, key=site, url=f"https://{site}.test/feed", site=f"{site}.test", title=site
        )
        db.add(source)
        await db.flush()
        for title, age in entries:
            address = f"https://{site}.test/{title}"
            moment = datetime.now(UTC) - age
            db.add(
                Article(
                    source_id=source.id,
                    url=address,
                    canonical_url=address,
                    title=title,
                    excerpt="",
                    lang=detect_language(title),
                    published_at=moment,
                )
            )


async def test_late_grouping_still_finds_the_same_event(
    session_factory: SessionFactory, db: AsyncSession
) -> None:
    await add_articles(
        session_factory,
        ("first", timedelta(hours=61)),
        ("second", timedelta(hours=60)),
        ("much-later", timedelta(hours=1)),
    )
    await embed_pending(session_factory, FakeEmbedder({"first": 1.0, "second": 1.0, "much-later": 1.0}))
    await assign_stories(session_factory, THRESHOLDS)
    stories = dict((await db.execute(select(Article.title, Article.story_id))).tuples().all())
    assert stories["first"] == stories["second"] != stories["much-later"]


async def test_one_rejected_article_does_not_block_the_rest(
    session_factory: SessionFactory, db: AsyncSession
) -> None:
    class PickyEmbedder(FakeEmbedder):
        async def embed(self, texts: Sequence[str]) -> list[list[float]]:
            if any(text.startswith("bad") for text in texts):
                raise RejectedInputError("status 400")
            return await super().embed(texts)

    await add_articles(session_factory, *((title, timedelta()) for title in ("a", "b", "bad", "c", "d")))
    embedder = PickyEmbedder({"a": 1.0, "b": 0.5, "c": 0.1, "d": -0.5})
    assert await embed_pending(session_factory, embedder) == 4
    assert await embed_pending(session_factory, embedder) == 0
    rejected = (await db.scalars(select(Article.title).where(Article.embedding_error.is_not(None)))).all()
    assert rejected == ["bad"]


async def test_languages_have_their_own_thresholds(session_factory: SessionFactory, db: AsyncSession) -> None:
    await add_articles(session_factory, ("event", timedelta(hours=3)), ("weak", timedelta(hours=2)))
    await add_articles(session_factory, ("событие", timedelta(hours=1)), site="b")
    await embed_pending(session_factory, FakeEmbedder({"event": 1.0, "weak": 0.7, "событие": 0.7}))
    await assign_stories(session_factory, THRESHOLDS)
    stories = dict((await db.execute(select(Article.title, Article.story_id))).tuples().all())
    assert stories["event"] != stories["weak"]
    assert stories["событие"] in {stories["event"], stories["weak"]}


async def test_wrong_model_does_not_mark_articles(session_factory: SessionFactory, db: AsyncSession) -> None:
    class WrongModel(FakeEmbedder):
        async def embed(self, texts: Sequence[str]) -> list[list[float]]:
            raise RejectedInputError("status 400")

    await add_articles(session_factory, ("a", timedelta()), ("b", timedelta()))
    with pytest.raises(EmbeddingError, match="every text"):
        await embed_pending(session_factory, WrongModel({}))
    assert await db.scalar(select(func.count(Article.embedding_error))) == 0
    assert await embed_pending(session_factory, FakeEmbedder({"a": 1.0, "b": 0.0})) == 2


async def test_finished_part_of_a_batch_is_kept(session_factory: SessionFactory, db: AsyncSession) -> None:
    class Interrupted(FakeEmbedder):
        async def embed(self, texts: Sequence[str]) -> list[list[float]]:
            if len(texts) == 4:
                raise RejectedInputError("status 400")
            if texts[0].startswith("c"):
                raise EmbeddingError("status 429")
            return await super().embed(texts)

    await add_articles(session_factory, *((title, timedelta()) for title in "abcd"))
    with pytest.raises(EmbeddingError, match="429"):
        await embed_pending(session_factory, Interrupted({"a": 1.0, "b": 0.0}))
    assert (await db.scalars(select(Article.title).where(Article.embedding.is_not(None)))).all() == ["a", "b"]
