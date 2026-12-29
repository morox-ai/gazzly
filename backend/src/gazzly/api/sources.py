from datetime import datetime
from typing import Any

from litestar import Controller, Request, Response, delete, get, post
from litestar.di import NamedDependency
from litestar.params import FromPath, JSONBody
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from gazzly.exceptions import (
    FetchError,
    GazzlyError,
    ParseError,
    SourceLimitError,
    SourceNotFoundError,
)
from gazzly.ingest.fetcher import Fetcher
from gazzly.ingest.subscriptions import follow_address, list_sources, preview_source, unfollow
from gazzly.models import SourceKind, User

PREVIEW_ITEMS = 5
PROBLEMS: dict[type[GazzlyError], tuple[int, str]] = {
    FetchError: (422, "unreachable"),
    ParseError: (422, "no_news"),
    SourceLimitError: (409, "limit"),
    SourceNotFoundError: (404, "not_found"),
}


class SourceAddress(BaseModel):
    address: str = Field(min_length=3, max_length=2000)


class SourceView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: SourceKind
    url: str
    site: str
    title: str
    last_fetched_at: datetime | None
    last_error: str | None


class PreviewItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    title: str
    url: str


class SourcePreview(BaseModel):
    kind: SourceKind
    site: str
    title: str
    items: list[PreviewItem]


def explain(_: Request[Any, Any, Any], error: GazzlyError) -> Response[dict[str, str]]:
    status, reason = PROBLEMS[type(error)]
    return Response({"reason": reason}, status_code=status)


class SourcesController(Controller):
    path = "/api/sources"
    exception_handlers = dict.fromkeys(PROBLEMS, explain)

    @get()
    async def index(
        self, request: Request[User, str, Any], db: NamedDependency[AsyncSession]
    ) -> list[SourceView]:
        return [SourceView.model_validate(source) for source in await list_sources(db, request.user.id)]

    @post("/preview", status_code=200)
    async def preview(
        self,
        data: JSONBody[SourceAddress],
        sessions: NamedDependency[async_sessionmaker[AsyncSession]],
        fetcher: NamedDependency[Fetcher],
    ) -> SourcePreview:
        found = await preview_source(sessions, fetcher, data.address)
        return SourcePreview(
            kind=found.kind,
            site=found.site,
            title=found.title,
            items=[PreviewItem.model_validate(item) for item in found.items[:PREVIEW_ITEMS]],
        )

    @post()
    async def add(
        self,
        request: Request[User, str, Any],
        data: JSONBody[SourceAddress],
        sessions: NamedDependency[async_sessionmaker[AsyncSession]],
        fetcher: NamedDependency[Fetcher],
    ) -> SourceView:
        source = await follow_address(sessions, fetcher, request.user.id, data.address)
        return SourceView.model_validate(source)

    @delete("/{source_id:int}")
    async def remove(
        self, request: Request[User, str, Any], source_id: FromPath[int], db: NamedDependency[AsyncSession]
    ) -> None:
        await unfollow(db, request.user.id, source_id)
