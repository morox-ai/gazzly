from typing import Annotated, Any

from litestar import Controller, Request, Response, delete, post, put
from litestar.di import NamedDependency
from litestar.params import JSONBody, PathParameter
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from gazzly.editions.reading import record_click, remove_reaction, set_reaction
from gazzly.exceptions import ArticleNotFoundError
from gazzly.models import DownReason, User, Vote

ArticleId = Annotated[int, PathParameter(gt=0, lt=2**31)]


class ReactionChange(BaseModel):
    vote: Vote
    reason: DownReason | None = None


def explain(_: Request[Any, Any, Any], __: ArticleNotFoundError) -> Response[dict[str, str]]:
    return Response({"reason": "not_found"}, status_code=404)


class ArticlesController(Controller):
    path = "/api/articles/{article_id:int}"
    exception_handlers = {ArticleNotFoundError: explain}

    @put("/reaction", status_code=204)
    async def react(
        self,
        request: Request[User, str, Any],
        article_id: ArticleId,
        data: JSONBody[ReactionChange],
        db: NamedDependency[AsyncSession],
    ) -> None:
        await set_reaction(db, request.user.id, article_id, data.vote, data.reason)

    @delete("/reaction")
    async def take_back(
        self, request: Request[User, str, Any], article_id: ArticleId, db: NamedDependency[AsyncSession]
    ) -> None:
        await remove_reaction(db, request.user.id, article_id)

    @post("/click", status_code=204)
    async def click(
        self, request: Request[User, str, Any], article_id: ArticleId, db: NamedDependency[AsyncSession]
    ) -> None:
        await record_click(db, request.user.id, article_id)
