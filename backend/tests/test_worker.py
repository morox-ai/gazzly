from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast
from uuid import uuid4

import pytest

from gazzly.editions.planner import Planner
from gazzly.ingest.collector import SourceReport
from gazzly.worker import INTERVAL, CycleReport, Worker, Workshop


@pytest.fixture
def plans() -> list[int]:
    return []


@pytest.fixture
def worker(monkeypatch: pytest.MonkeyPatch, plans: list[int]) -> Worker:
    ready = Worker(cast(Workshop, SimpleNamespace(settings=None, factory=None, model=None, embedder=None)))

    async def build_due() -> int:
        plans.append(1)
        return 0

    monkeypatch.setattr(ready, "_planner", SimpleNamespace(build_due=build_due))
    return ready


async def test_edition_waits_until_news_are_collected(
    worker: Worker, plans: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def run_cycle(*_: object) -> CycleReport:
        return CycleReport(sources=[SourceReport("a")])

    monkeypatch.setattr("gazzly.worker.run_cycle", run_cycle)
    await worker.plan()
    assert plans == []
    await worker.collect()
    await worker.plan()
    assert len(plans) == 1


async def test_collection_is_repeated_soon_after_a_silent_network(
    worker: Worker, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []
    clock = [1_000_000.0]

    async def run_cycle(*_: object) -> CycleReport:
        calls.append(clock[0])
        return CycleReport(sources=[SourceReport("a", error="offline" if len(calls) == 1 else None)])

    monkeypatch.setattr("gazzly.worker.run_cycle", run_cycle)
    monkeypatch.setattr("gazzly.worker.time", SimpleNamespace(time=lambda: clock[0]))
    for _ in range(INTERVAL // 60):
        await worker.collect()
        clock[0] += 60
    assert len(calls) == 2


def test_attempts_become_rarer() -> None:
    planner = Planner(cast(Any, None), cast(Any, None), cast(Any, None))
    user, day = uuid4(), date(2026, 12, 25)
    waits = []
    for _ in range(5):
        planner._postpone(user, day)
        waits.append(round((planner._retry_at[user, day] - datetime.now(UTC)) / timedelta(minutes=1)))
    assert waits == [10, 20, 40, 60, 60]
