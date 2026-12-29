import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

from sqlalchemy import exists, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from gazzly.db import SessionFactory
from gazzly.exceptions import FetchError, ParseError
from gazzly.ingest.discovery import read_listing
from gazzly.ingest.fetcher import Fetcher, Page
from gazzly.ingest.items import Item, collapse, detect_language, shorten
from gazzly.ingest.pages import extract_content
from gazzly.ingest.urls import canonicalize
from gazzly.models import Article, Source, SourceKind, UserSource

MAX_AGE = timedelta(hours=48)
RETRY_PERIOD = timedelta(hours=3)
SHORT_EXCERPT = 200
MAX_PAGES_PER_RUN = 40
MAX_BASELINE_PAGES = 10
MAX_RETRIES_PER_RUN = 200
PARALLEL_SOURCES = 8

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SourceReport:
    source: str
    added: int = 0
    error: str | None = None


def without_nul(value: str | None) -> str | None:
    return value.replace("\x00", "") if value else None


def is_first_run(source: Source, now: datetime) -> bool:
    return source.last_fetched_at is None or source.last_fetched_at < now - MAX_AGE


async def enrich(fetcher: Fetcher, item: Item, trust_label: bool) -> Item:
    page = await fetcher.get(item.url)
    content = await asyncio.to_thread(extract_content, page.text, page.url)
    return replace(
        item,
        title=item.title if trust_label else content.title or item.title,
        excerpt=item.excerpt or shorten(collapse(content.text)),
        text=content.text or item.text,
        published_at=item.published_at or content.published_at,
    )


def needs_page(item: Item, kind: SourceKind) -> bool:
    return kind is SourceKind.HTML or (item.text is None and len(item.excerpt) < SHORT_EXCERPT)


async def enrich_new(
    fetcher: Fetcher, items: Sequence[Item], source: Source, now: datetime
) -> list[tuple[Item, bool]]:
    baseline = source.kind is SourceKind.HTML and is_first_run(source, now)
    limit = MAX_BASELINE_PAGES if baseline else MAX_PAGES_PER_RUN
    wanted = [item.url for item in items if needs_page(item, source.kind)]
    chosen, postponed = set(wanted[:limit]), set(wanted[limit:])

    async def prepare(item: Item) -> tuple[Item, bool]:
        if item.url not in chosen:
            return item, item.url in postponed and not baseline
        try:
            return await enrich(fetcher, item, trust_label=source.kind is not SourceKind.HTML), False
        except FetchError as err:
            return item, err.temporary and not baseline
        except ParseError:
            return item, False

    async with asyncio.TaskGroup() as group:
        tasks = [group.create_task(prepare(item)) for item in items]
    return [task.result() for task in tasks]


def is_fresh(item: Item, now: datetime) -> bool:
    return item.published_at is None or item.published_at >= now - MAX_AGE


async def select_new(db: AsyncSession, source: Source, items: Sequence[Item], now: datetime) -> list[Item]:
    by_url = {canonicalize(item.url): item for item in items if is_fresh(item, now)}
    known = await db.scalars(
        select(Article.canonical_url).where(Article.source_id == source.id, Article.canonical_url.in_(by_url))
    )
    for url in known:
        del by_url[url]
    return list(by_url.values())


async def save_articles(
    db: AsyncSession, source: Source, items: Sequence[tuple[Item, bool]], now: datetime
) -> int:
    undated = None if is_first_run(source, now) else now
    rows = [
        {
            "source_id": source.id,
            "url": item.url,
            "canonical_url": canonicalize(item.url),
            "title": item.title,
            "excerpt": item.excerpt,
            "text": without_nul(item.text),
            "lang": detect_language(f"{item.title} {item.excerpt}"),
            "page_pending": page_pending,
            "published_at": min(item.published_at, now) if item.published_at else undated,
        }
        for item, page_pending in items
    ]
    if not rows:
        return 0
    statement = insert(Article).on_conflict_do_nothing().returning(Article.id)
    return len((await db.scalars(statement, rows)).all())


async def collect(factory: SessionFactory, fetcher: Fetcher, source: Source, page: Page) -> int:
    now = datetime.now(UTC)
    listing = await read_listing(fetcher, page, source.kind)
    if not listing.items and source.kind is SourceKind.HTML:
        raise ParseError(f"{source.url} has no news items")
    async with factory() as db:
        new = await select_new(db, source, listing.items, now)
    enriched = await enrich_new(fetcher, new, source, now)
    async with factory.begin() as db:
        return await save_articles(db, source, enriched, now)


async def record_success(factory: SessionFactory, source: Source, **validators: str | None) -> None:
    values = {"last_error": None, "failures": 0, "last_fetched_at": datetime.now(UTC), **validators}
    async with factory.begin() as db:
        await db.execute(update(Source).where(Source.id == source.id).values(values))


async def record_failure(factory: SessionFactory, source: Source, error: str) -> SourceReport:
    values = {"last_error": error, "failures": Source.failures + 1}
    async with factory.begin() as db:
        await db.execute(update(Source).where(Source.id == source.id).values(values))
    return SourceReport(source.title, error=error)


async def ingest_source(factory: SessionFactory, fetcher: Fetcher, source: Source) -> SourceReport:
    try:
        page = await fetcher.get_if_changed(source.url, source.etag, source.last_modified)
        if page is None:
            await record_success(factory, source)
            return SourceReport(source.title)
        added = await collect(factory, fetcher, source, page)
        reusable = source.kind is not SourceKind.SITEMAP
        await record_success(
            factory,
            source,
            etag=page.etag if reusable else None,
            last_modified=page.last_modified if reusable else None,
        )
        return SourceReport(source.title, added=added)
    except (FetchError, ParseError) as err:
        return await record_failure(factory, source, str(err))
    except Exception as err:
        logger.exception("Collecting %s failed", source.url)
        return await record_failure(factory, source, f"unexpected {type(err).__name__}")


async def retry_page(factory: SessionFactory, fetcher: Fetcher, article: Article, kind: SourceKind) -> None:
    now = datetime.now(UTC)
    item = Item(article.url, article.title, article.excerpt, article.text, article.published_at)
    pending = False
    try:
        item = await enrich(fetcher, item, trust_label=kind is not SourceKind.HTML)
    except FetchError as err:
        pending = err.temporary and article.fetched_at >= now - RETRY_PERIOD
    except ParseError:
        pass
    values = {
        "title": item.title,
        "excerpt": item.excerpt,
        "text": without_nul(item.text),
        "lang": detect_language(f"{item.title} {item.excerpt}"),
        "page_pending": pending,
    }
    async with factory.begin() as db:
        await db.execute(update(Article).where(Article.id == article.id).values(values))


async def retry_pages(factory: SessionFactory, fetcher: Fetcher) -> None:
    async with factory() as db:
        rows = await db.execute(
            select(Article, Source.kind)
            .join(Source, Source.id == Article.source_id)
            .where(Article.page_pending)
            .order_by(Article.id)
            .limit(MAX_RETRIES_PER_RUN)
        )
        waiting = rows.tuples().all()
    async with asyncio.TaskGroup() as group:
        for article, kind in waiting:
            group.create_task(retry_page(factory, fetcher, article, kind))


async def ingest_all(factory: SessionFactory, fetcher: Fetcher) -> list[SourceReport]:
    await retry_pages(factory, fetcher)
    followed = exists().where(UserSource.source_id == Source.id)
    async with factory() as db:
        sources = (await db.scalars(select(Source).where(or_(Source.is_catalog, followed)))).all()
    slots = asyncio.Semaphore(PARALLEL_SOURCES)

    async def run(source: Source) -> SourceReport:
        async with slots:
            return await ingest_source(factory, fetcher, source)

    async with asyncio.TaskGroup() as group:
        tasks = [group.create_task(run(source)) for source in sources]
    return [task.result() for task in tasks]
