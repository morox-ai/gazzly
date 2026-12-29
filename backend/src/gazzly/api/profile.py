from typing import Annotated, Any

from litestar import Controller, Request, delete, get, put
from litestar.di import NamedDependency
from litestar.params import JSONBody
from pydantic import BaseModel, BeforeValidator, StringConstraints
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from gazzly.api.editions import StoryView, view_article
from gazzly.editions.reading import load_reactions
from gazzly.models import Profile, User
from gazzly.ranking.onboarding import sample_articles


def without_nul(value: object) -> object:
    return value.replace("\x00", "") if isinstance(value, str) else value


class ProfileView(BaseModel):
    interests: str
    learned: str


class ProfileChange(BaseModel):
    interests: Annotated[
        str,
        BeforeValidator(without_nul),
        StringConstraints(strip_whitespace=True, min_length=3, max_length=3000),
    ]


@get("/api/onboarding")
async def get_onboarding(
    request: Request[User, str, Any], db: NamedDependency[AsyncSession]
) -> list[StoryView]:
    sample = await sample_articles(db)
    reactions = await load_reactions(db, request.user.id, [article.id for article, _ in sample])
    return [view_article(article, source, reactions.get(article.id)) for article, source in sample]


class ProfileController(Controller):
    path = "/api/profile"

    @get()
    async def show(self, request: Request[User, str, Any], db: NamedDependency[AsyncSession]) -> ProfileView:
        profile = await db.get(Profile, request.user.id)
        if profile is None:
            return ProfileView(interests="", learned="")
        return ProfileView(interests=profile.interests, learned=profile.learned)

    @put()
    async def change(
        self,
        request: Request[User, str, Any],
        data: JSONBody[ProfileChange],
        db: NamedDependency[AsyncSession],
    ) -> ProfileView:
        values = {"interests": data.interests}
        learned = await db.scalar(
            insert(Profile)
            .values(user_id=request.user.id, **values)
            .on_conflict_do_update(index_elements=[Profile.user_id], set_=values)
            .returning(Profile.learned)
        )
        return ProfileView(interests=data.interests, learned=learned or "")

    @delete("/learned")
    async def forget(self, request: Request[User, str, Any], db: NamedDependency[AsyncSession]) -> None:
        profile = await db.get(Profile, request.user.id)
        if profile:
            profile.learned = ""
            profile.learned_at = profile.forgotten_at = await db.scalar(func.now())
