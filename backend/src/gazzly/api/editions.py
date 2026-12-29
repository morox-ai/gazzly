from collections.abc import Sequence
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from litestar import Controller, Request, Response, get
from litestar.di import NamedDependency
from litestar.params import FromPath
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from gazzly.editions.reading import Entry, list_dates, load_entries, open_edition
from gazzly.exceptions import EditionNotFoundError
from gazzly.models import Article, DownReason, Edition, Reaction, Section, Source, User, Vote

LARGE_SCORE = 78
LARGE_SHARE = 4
LARGE_STEP = 3


class Size(StrEnum):
    LEAD = "lead"
    LARGE = "large"
    TEXT = "text"


class StoryView(BaseModel):
    id: int
    text: str
    language: str
    url: str
    source: str
    other_sources: int = 0
    size: Size = Size.TEXT
    vote: Vote | None = None
    reason: DownReason | None = None


class SiteView(BaseModel):
    site: str
    stories: list[StoryView]


class EditionView(BaseModel):
    date: date
    published_at: datetime
    stories: list[StoryView]
    sites: list[SiteView]


def view_story(entry: Entry, size: Size) -> StoryView:
    return StoryView(
        id=entry.article.id,
        text=entry.article.summary or entry.article.title,
        language=entry.article.lang,
        url=entry.article.url,
        source=entry.source.title,
        other_sources=entry.other_sources,
        size=size,
        vote=entry.vote,
        reason=entry.reason,
    )


def view_article(article: Article, source: Source, reaction: Reaction | None) -> StoryView:
    return StoryView(
        id=article.id,
        text=article.title,
        language=article.lang,
        url=article.url,
        source=source.title,
        vote=reaction.vote if reaction else None,
        reason=reaction.reason if reaction else None,
    )


def size_of(index: int, entry: Entry, total: int) -> Size:
    if index == 0:
        return Size.LEAD
    turn, offset = divmod(index - 1, LARGE_STEP)
    has_turn = offset == 0 and turn < max(total // LARGE_SHARE, 1)
    return Size.LARGE if has_turn and entry.item.score >= LARGE_SCORE else Size.TEXT


def view_edition(edition: Edition, entries: Sequence[Entry]) -> EditionView:
    main = [entry for entry in entries if entry.item.section is Section.MAIN]
    sites: dict[str, SiteView] = {}
    for entry in entries:
        if entry.item.section is Section.OWN:
            view = sites.setdefault(entry.source.site, SiteView(site=entry.source.site, stories=[]))
            view.stories.append(view_story(entry, Size.TEXT))
    return EditionView(
        date=edition.date,
        published_at=edition.publish_at,
        stories=[view_story(entry, size_of(index, entry, len(main))) for index, entry in enumerate(main)],
        sites=list(sites.values()),
    )


def explain(_: Request[Any, Any, Any], __: EditionNotFoundError) -> Response[dict[str, str]]:
    return Response({"reason": "no_edition"}, status_code=404)


class EditionsController(Controller):
    path = "/api/editions"
    exception_handlers = {EditionNotFoundError: explain}

    @get()
    async def index(self, request: Request[User, str, Any], db: NamedDependency[AsyncSession]) -> list[date]:
        return list(await list_dates(db, request.user.id))

    @get("/latest")
    async def latest(
        self, request: Request[User, str, Any], db: NamedDependency[AsyncSession]
    ) -> EditionView:
        edition = await open_edition(db, request.user.id, None)
        return view_edition(edition, await load_entries(db, request.user.id, edition))

    @get("/{day:date}")
    async def by_date(
        self, request: Request[User, str, Any], day: FromPath[date], db: NamedDependency[AsyncSession]
    ) -> EditionView:
        edition = await open_edition(db, request.user.id, day)
        return view_edition(edition, await load_entries(db, request.user.id, edition))
