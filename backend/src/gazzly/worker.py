import asyncio
import logging
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import httpx
from sqlalchemy import text

from gazzly.db import SessionFactory, create_engine, create_session_factory
from gazzly.editions.planner import Planner
from gazzly.exceptions import EmbeddingError
from gazzly.ingest.catalog import sync_catalog
from gazzly.ingest.collector import SourceReport, ingest_all
from gazzly.ingest.fetcher import open_fetcher
from gazzly.ingest.stories import StoryThresholds, assign_stories, embed_pending
from gazzly.llm.codex import CodexClient, LanguageModel
from gazzly.llm.embeddings import Embedder, OpenRouterEmbedder
from gazzly.settings import Settings, load_settings

INTERVAL = 30 * 60
OFFLINE_INTERVAL = 5 * 60
TICK = 60
INGEST_LOCK = 4_201_001

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class CycleReport:
    sources: list[SourceReport] = field(default_factory=list)
    embedded: int = 0
    skipped: str | None = None

    @property
    def is_offline(self) -> bool:
        return bool(self.sources) and all(source.error for source in self.sources)


@asynccontextmanager
async def ingest_lock(factory: SessionFactory) -> AsyncGenerator[bool]:
    async with factory.begin() as db:
        yield bool(await db.scalar(text("select pg_try_advisory_xact_lock(:key)"), {"key": INGEST_LOCK}))


async def understand(factory: SessionFactory, embedder: Embedder, thresholds: StoryThresholds) -> int:
    try:
        return await embed_pending(factory, embedder)
    except EmbeddingError as err:
        logger.warning("Embeddings are postponed: %s", err)
        return 0
    finally:
        await assign_stories(factory, thresholds)


async def run_cycle(
    settings: Settings, factory: SessionFactory, transport: httpx.AsyncBaseTransport | None = None
) -> CycleReport:
    async with ingest_lock(factory) as acquired:
        if not acquired:
            return CycleReport(skipped="another collection is running")
        async with factory.begin() as db:
            await sync_catalog(db, settings.disabled_sites)
        async with open_fetcher(transport) as fetcher:
            report = CycleReport(sources=await ingest_all(factory, fetcher))
        if not settings.openrouter_api_key.get_secret_value():
            logger.warning("GAZZLY_OPENROUTER_API_KEY is empty, embeddings are postponed")
            return report
        async with httpx.AsyncClient(transport=transport) as http:
            embedder = OpenRouterEmbedder(settings, http)
            thresholds = StoryThresholds(settings.story_similarity, settings.translated_story_similarity)
            report.embedded = await understand(factory, embedder, thresholds)
            logger.info("Embedded %d articles with %d tokens", report.embedded, embedder.tokens)
        return report


def log_report(report: CycleReport) -> None:
    if report.skipped:
        logger.info("Skipped: %s", report.skipped)
        return
    for source in report.sources:
        if source.error:
            logger.warning("%s: %s", source.source, source.error)
    added = sum(source.added for source in report.sources)
    logger.info("Collected %d new articles from %d sources", added, len(report.sources))


async def run_once() -> CycleReport:
    settings = load_settings()
    engine = create_engine(settings.database.url)
    try:
        return await run_cycle(settings, create_session_factory(engine))
    finally:
        await engine.dispose()


@dataclass(frozen=True, slots=True)
class Workshop:
    settings: Settings
    factory: SessionFactory
    model: LanguageModel
    embedder: Embedder


@asynccontextmanager
async def open_workshop() -> AsyncGenerator[Workshop]:
    settings = load_settings()
    engine = create_engine(settings.database.url)
    async with httpx.AsyncClient() as http:
        yield Workshop(
            settings,
            create_session_factory(engine),
            CodexClient(settings.codex_model, settings.codex_effort),
            OpenRouterEmbedder(settings, http),
        )
    await engine.dispose()


class Worker:
    def __init__(self, workshop: Workshop) -> None:
        self._workshop = workshop
        self._planner = Planner(workshop.factory, workshop.model, workshop.embedder)
        self._collected_at = 0.0
        self._next_collection = 0.0

    async def collect(self) -> None:
        if time.time() < self._next_collection:
            return
        is_offline = False
        try:
            report = await run_cycle(self._workshop.settings, self._workshop.factory)
            log_report(report)
            is_offline = report.is_offline
        except Exception:
            logger.exception("The collection cycle failed")
        self._collected_at = time.time()
        self._next_collection = self._collected_at + (OFFLINE_INTERVAL if is_offline else INTERVAL)

    async def plan(self) -> None:
        if time.time() > self._collected_at + 2 * INTERVAL:
            return
        try:
            await self._planner.build_due()
        except Exception:
            logger.exception("Planning editions failed")


async def repeat(job: Callable[[], Awaitable[None]]) -> None:
    while True:
        await job()
        await asyncio.sleep(TICK)


async def run_forever() -> None:
    async with open_workshop() as workshop, asyncio.TaskGroup() as group:
        worker = Worker(workshop)
        group.create_task(repeat(worker.collect))
        group.create_task(repeat(worker.plan))


def configure_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)


def main() -> None:
    configure_logging()
    asyncio.run(run_forever())


if __name__ == "__main__":
    main()
