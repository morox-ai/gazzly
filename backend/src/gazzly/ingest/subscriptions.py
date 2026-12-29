import asyncio
from collections.abc import Sequence
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from gazzly.db import SessionFactory
from gazzly.exceptions import FetchError, SourceLimitError, SourceNotFoundError
from gazzly.ingest.discovery import DiscoveredSource, discover, read_listing
from gazzly.ingest.fetcher import Fetcher
from gazzly.ingest.urls import normalize_address, site_of, source_key
from gazzly.models import Source, UserSource

MAX_SOURCES = 50
MAX_ID = 2**31 - 1
DISCOVERY_TIMEOUT = 60


async def find_catalog_source(factory: SessionFactory, address: str) -> Source | None:
    url = normalize_address(address)
    if urlsplit(url).path.strip("/"):
        return None
    async with factory() as db:
        return await db.scalar(select(Source).where(Source.is_catalog, Source.site == site_of(url)))


async def discover_in_time(fetcher: Fetcher, address: str) -> DiscoveredSource:
    try:
        async with asyncio.timeout(DISCOVERY_TIMEOUT):
            return await discover(fetcher, address)
    except TimeoutError as err:
        raise FetchError(f"{address} takes too long to answer") from err


async def preview_source(factory: SessionFactory, fetcher: Fetcher, address: str) -> DiscoveredSource:
    known = await find_catalog_source(factory, address)
    if known is None:
        return await discover_in_time(fetcher, address)
    listing = await read_listing(fetcher, await fetcher.get(known.url), known.kind)
    return DiscoveredSource(known.kind, known.url, known.site, known.title, listing.items)


async def follow_address(factory: SessionFactory, fetcher: Fetcher, user_id: UUID, address: str) -> Source:
    source = await find_catalog_source(factory, address)
    found = None if source else await discover_in_time(fetcher, address)
    async with factory.begin() as db:
        if found:
            source = await save_source(db, found)
        if source is None:
            raise SourceNotFoundError(f"{address} was not saved")
        await follow(db, user_id, source)
        return source


async def list_sources(db: AsyncSession, user_id: UUID) -> Sequence[Source]:
    statement = (
        select(Source)
        .join(UserSource, UserSource.source_id == Source.id)
        .where(UserSource.user_id == user_id)
        .order_by(UserSource.created_at, Source.id)
    )
    return (await db.scalars(statement)).all()


async def save_source(db: AsyncSession, found: DiscoveredSource) -> Source:
    key = source_key(found.url)
    await db.execute(
        insert(Source)
        .values(key=key, url=found.url, site=found.site, title=found.title, kind=found.kind)
        .on_conflict_do_nothing(index_elements=[Source.key])
    )
    return (await db.scalars(select(Source).where(Source.key == key))).one()


async def follow(db: AsyncSession, user_id: UUID, source: Source) -> None:
    followed = (await db.scalars(select(UserSource.source_id).where(UserSource.user_id == user_id))).all()
    if source.id not in followed and len(followed) >= MAX_SOURCES:
        raise SourceLimitError(f"at most {MAX_SOURCES} sites can be followed")
    await db.execute(insert(UserSource).values(user_id=user_id, source_id=source.id).on_conflict_do_nothing())


async def unfollow(db: AsyncSession, user_id: UUID, source_id: int) -> None:
    if source_id > MAX_ID:
        raise SourceNotFoundError(f"source {source_id} is not followed")
    removed = await db.scalar(
        delete(UserSource)
        .where(UserSource.user_id == user_id, UserSource.source_id == source_id)
        .returning(UserSource.source_id)
    )
    if removed is None:
        raise SourceNotFoundError(f"source {source_id} is not followed")
