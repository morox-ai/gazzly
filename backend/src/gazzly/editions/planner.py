import logging
from collections import Counter
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, func, select

from gazzly.db import SessionFactory
from gazzly.editions.builder import build_edition
from gazzly.editions.schedule import Slot, current_slot
from gazzly.exceptions import EditionPostponedError, NoNewsError
from gazzly.llm.codex import LanguageModel
from gazzly.llm.embeddings import Embedder
from gazzly.models import Edition, Profile, User

RETRY_AFTER = timedelta(minutes=10)
MAX_WAIT = timedelta(hours=1)
TOO_LATE = timedelta(hours=20)

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Order:
    user_id: UUID
    slot: Slot
    is_first: bool

    def publication(self, now: datetime) -> Slot:
        if self.is_first:
            return replace(self.slot, publish_at=min(self.slot.publish_at, now))
        return self.slot


class Planner:
    def __init__(self, factory: SessionFactory, model: LanguageModel, embedder: Embedder) -> None:
        self._factory = factory
        self._model = model
        self._embedder = embedder
        self._retry_at: dict[tuple[UUID, date], datetime] = {}
        self._failures: Counter[tuple[UUID, date]] = Counter()

    async def due(self, now: datetime) -> list[Order]:
        async with self._factory() as db:
            users = (
                await db.execute(
                    select(User.id, User.timezone)
                    .join(Profile, and_(Profile.user_id == User.id, Profile.interests != ""))
                    .order_by(User.created_at)
                )
            ).tuples()
            waiting = []
            for user_id, timezone in users:
                slot = current_slot(now, timezone)
                latest = await db.scalar(select(func.max(Edition.date)).where(Edition.user_id == user_id))
                is_first = latest is None
                is_new = is_first or slot.date > latest
                if not is_first and now >= slot.publish_at + TOO_LATE:
                    continue
                if is_new and self._retry_at.get((user_id, slot.date), now) <= now:
                    waiting.append(Order(user_id, slot, is_first=is_first))
            return waiting

    def _postpone(self, user_id: UUID, day: date) -> None:
        self._failures[user_id, day] += 1
        wait = min(RETRY_AFTER * 2 ** (self._failures[user_id, day] - 1), MAX_WAIT)
        self._retry_at[user_id, day] = datetime.now(UTC) + wait

    async def build_due(self) -> int:
        built = 0
        for order in await self.due(datetime.now(UTC)):
            now = datetime.now(UTC)
            user_id, slot = order.user_id, order.publication(now)
            try:
                report = await build_edition(
                    self._factory,
                    self._model,
                    self._embedder,
                    user_id,
                    slot,
                )
            except NoNewsError as err:
                logger.info("The edition for %s waits: %s", slot.date, err)
                self._retry_at[user_id, slot.date] = datetime.now(UTC) + RETRY_AFTER
                continue
            except EditionPostponedError as err:
                logger.warning("The edition for %s is postponed: %s", slot.date, err)
                self._postpone(user_id, slot.date)
                continue
            except Exception:
                logger.exception("Building the edition for %s failed", slot.date)
                self._postpone(user_id, slot.date)
                continue
            if report:
                built += 1
                logger.info("Edition for %s is ready: %s", slot.date, report)
        return built
