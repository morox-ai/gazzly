from datetime import date, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import JSON, DateTime, Enum, ForeignKey, Index, MetaData, UniqueConstraint, func, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

EMBEDDING_DIMENSIONS = 1024

AWAITS_EMBEDDING = (
    "embedding is null and embedding_error is null and published_at is not null and not page_pending"
)

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = {datetime: DateTime(timezone=True)}


class User(Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    google_sub: Mapped[str] = mapped_column(unique=True)
    email: Mapped[str]
    name: Mapped[str]
    timezone: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Invite(Base):
    __tablename__ = "invites"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(unique=True)
    label: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    revoked_at: Mapped[datetime | None]


class LoginSession(Base):
    __tablename__ = "sessions"

    token_hash: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(index=True)


def enum_values(kinds: type[StrEnum]) -> list[str]:
    return [kind.value for kind in kinds]


class SourceKind(StrEnum):
    RSS = "rss"
    SITEMAP = "sitemap"
    HTML = "html"


class Source(Base):
    __tablename__ = "sources"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[SourceKind] = mapped_column(
        Enum(
            SourceKind,
            native_enum=False,
            length=16,
            values_callable=enum_values,
        )
    )
    key: Mapped[str] = mapped_column(unique=True)
    url: Mapped[str]
    site: Mapped[str] = mapped_column(index=True)
    title: Mapped[str]
    is_catalog: Mapped[bool] = mapped_column(server_default=text("false"))
    etag: Mapped[str | None]
    last_modified: Mapped[str | None]
    last_fetched_at: Mapped[datetime | None]
    last_error: Mapped[str | None]
    failures: Mapped[int] = mapped_column(server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class UserSource(Base):
    __tablename__ = "user_sources"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    source_id: Mapped[int] = mapped_column(
        ForeignKey("sources.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Story(Base):
    __tablename__ = "stories"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Article(Base):
    __tablename__ = "articles"
    __table_args__ = (
        UniqueConstraint("source_id", "canonical_url"),
        Index(
            "ix_articles_pending",
            "id",
            postgresql_where=text(AWAITS_EMBEDDING),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"))
    story_id: Mapped[int | None] = mapped_column(ForeignKey("stories.id", ondelete="SET NULL"), index=True)
    url: Mapped[str]
    canonical_url: Mapped[str]
    title: Mapped[str]
    excerpt: Mapped[str]
    text: Mapped[str | None]
    lang: Mapped[str]
    page_pending: Mapped[bool] = mapped_column(server_default=text("false"))
    published_at: Mapped[datetime | None] = mapped_column(index=True)
    fetched_at: Mapped[datetime] = mapped_column(server_default=func.now())
    embedding: Mapped[list[float] | None] = mapped_column(VECTOR(EMBEDDING_DIMENSIONS))
    embedding_model: Mapped[str | None]
    embedding_error: Mapped[str | None]
    summary: Mapped[str | None]
    ready_at: Mapped[datetime | None]


class Profile(Base):
    __tablename__ = "profiles"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    interests: Mapped[str] = mapped_column(server_default="")
    learned: Mapped[str] = mapped_column(server_default="")
    learned_at: Mapped[datetime | None]
    forgotten_at: Mapped[datetime | None]
    topics_key: Mapped[str | None]


class ProfileTopic(Base):
    __tablename__ = "profile_topics"

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("profiles.user_id", ondelete="CASCADE"), primary_key=True
    )
    language: Mapped[str] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    text: Mapped[str]
    embedding: Mapped[list[float]] = mapped_column(VECTOR(EMBEDDING_DIMENSIONS))


class Vote(StrEnum):
    UP = "up"
    DOWN = "down"


class DownReason(StrEnum):
    NOT_MY_TOPIC = "not_my_topic"
    ALREADY_KNOWN = "already_known"
    WEAK = "weak"


class Reaction(Base):
    __tablename__ = "reactions"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    article_id: Mapped[int] = mapped_column(
        ForeignKey("articles.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    vote: Mapped[Vote] = mapped_column(Enum(Vote, native_enum=False, length=16, values_callable=enum_values))
    reason: Mapped[DownReason | None] = mapped_column(
        Enum(DownReason, native_enum=False, length=16, values_callable=enum_values)
    )
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class LinkClick(Base):
    __tablename__ = "link_clicks"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    article_id: Mapped[int] = mapped_column(
        ForeignKey("articles.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    clicked_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Edition(Base):
    __tablename__ = "editions"
    __table_args__ = (UniqueConstraint("user_id", "date"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    date: Mapped[date]
    covers_until: Mapped[datetime]
    publish_at: Mapped[datetime]
    built_at: Mapped[datetime] = mapped_column(server_default=func.now())
    opened_at: Mapped[datetime | None]


class Section(StrEnum):
    MAIN = "main"
    OWN = "own"


class EditionItem(Base):
    __tablename__ = "edition_items"
    __table_args__ = (UniqueConstraint("edition_id", "article_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    edition_id: Mapped[int] = mapped_column(ForeignKey("editions.id", ondelete="CASCADE"))
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id", ondelete="CASCADE"), index=True)
    section: Mapped[Section] = mapped_column(
        Enum(Section, native_enum=False, length=16, values_callable=enum_values)
    )
    position: Mapped[int]
    score: Mapped[float]
    is_exploration: Mapped[bool] = mapped_column(server_default=text("false"))
    features: Mapped[dict[str, float]] = mapped_column(JSON)
