from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from itertools import chain, zip_longest

import numpy as np
from numpy.typing import NDArray

from gazzly.models import DownReason, Vote

type Vector = NDArray[np.float32]
type Matrix = NDArray[np.float32]

HALF_LIFE = timedelta(days=45)
FULL_TRUST_REACTIONS = 20
NEIGHBOURS = 3
CLICK_WEIGHT = 0.3
UNEXPLAINED_WEIGHT = 0.5
SIMILAR_FLOOR = 0.4
SIMILAR_CEILING = 0.85
WEAK_SOURCE_PENALTY = 0.15
FULL_TEXT = 3000
REPRESENTATIVE_MARGIN = 0.25
TOPIC_FLOOR = 0.27
TOPIC_CEILING = 0.55
MAX_CANDIDATES = 70
MAX_EVENTS = 15
MAX_SOURCE_SHARE = 0.4


@dataclass(frozen=True, slots=True)
class Signal:
    vector: Vector
    source_id: int
    vote: Vote
    reason: DownReason | None
    moment: datetime
    is_click: bool = False


@dataclass(slots=True)
class Candidate:
    article_id: int
    story_id: int
    source_id: int
    vector: Vector
    published_at: datetime
    language: str = "en"
    coverage: int = 1
    text_length: int = FULL_TEXT
    relevance: Vector = field(default_factory=lambda: np.zeros(0, dtype=np.float32))
    features: dict[str, float] = field(default_factory=dict)
    preliminary: float = 0.0


@dataclass(frozen=True, slots=True)
class Taste:
    topics: Mapping[str, Matrix]
    signals: Sequence[Signal]


def decay(moment: datetime, now: datetime) -> float:
    return float(0.5 ** (max(now - moment, timedelta()) / HALF_LIFE))


def topic_relevance(candidate: Candidate, topics: Mapping[str, Matrix]) -> Vector:
    matrix = topics.get(candidate.language)
    if matrix is None:
        return np.zeros(0, dtype=np.float32)
    return np.clip((matrix @ candidate.vector - TOPIC_FLOOR) / (TOPIC_CEILING - TOPIC_FLOOR), 0, 1)


def closeness(vectors: NDArray[np.float32], examples: Sequence[tuple[Vector, float]]) -> NDArray[np.float32]:
    if not examples:
        return np.zeros(len(vectors), dtype=np.float32)
    matrix = np.stack([vector for vector, _ in examples])
    weights = np.array([weight for _, weight in examples], dtype=np.float32)
    span = SIMILAR_CEILING - SIMILAR_FLOOR
    similar = np.clip((vectors @ matrix.T - SIMILAR_FLOOR) / span, 0, 1) * weights
    top = np.sort(similar, axis=1)[:, ::-1][:, :NEIGHBOURS]
    return 0.7 * top[:, 0] + 0.3 * top.mean(axis=1)


def tells_taste(signal: Signal) -> bool:
    return not signal.is_click and signal.reason in {None, DownReason.NOT_MY_TOPIC}


def liked_examples(signals: Sequence[Signal], now: datetime) -> list[tuple[Vector, float]]:
    return [
        (signal.vector, decay(signal.moment, now) * (CLICK_WEIGHT if signal.is_click else 1))
        for signal in signals
        if signal.vote is Vote.UP
    ]


def disliked_examples(signals: Sequence[Signal], now: datetime) -> list[tuple[Vector, float]]:
    weights = {DownReason.NOT_MY_TOPIC: 1.0, None: UNEXPLAINED_WEIGHT}
    return [
        (signal.vector, decay(signal.moment, now) * weights[signal.reason])
        for signal in signals
        if signal.vote is Vote.DOWN and signal.reason in weights
    ]


def source_penalties(signals: Sequence[Signal], now: datetime) -> Mapping[int, float]:
    weak: defaultdict[int, float] = defaultdict(float)
    total: Counter[int] = Counter()
    for signal in signals:
        if signal.is_click:
            continue
        total[signal.source_id] += 1
        if signal.reason is DownReason.WEAK:
            weak[signal.source_id] += decay(signal.moment, now)
    return {source: WEAK_SOURCE_PENALTY * value / (total[source] + 2) * 3 for source, value in weak.items()}


def score_candidates(candidates: Sequence[Candidate], taste: Taste, now: datetime) -> list[Candidate]:
    if not candidates:
        return []
    vectors = np.stack([candidate.vector for candidate in candidates])
    votes = sum(tells_taste(signal) for signal in taste.signals)
    trust = min(votes / FULL_TRUST_REACTIONS, 1)
    liked = closeness(vectors, liked_examples(taste.signals, now))
    disliked = closeness(vectors, disliked_examples(taste.signals, now))
    penalties = source_penalties(taste.signals, now)
    for index, candidate in enumerate(candidates):
        candidate.relevance = topic_relevance(candidate, taste.topics)
        profile = float(candidate.relevance.max(initial=0)) if taste.topics else 0.5
        age = max(now - candidate.published_at, timedelta()) / timedelta(hours=48)
        features = {
            "profile": profile,
            "liked": float(liked[index]),
            "disliked": float(disliked[index]),
            "coverage": min(candidate.coverage - 1, 4) / 4,
            "freshness": 1 - min(age, 1),
            "source_penalty": min(penalties.get(candidate.source_id, 0), WEAK_SOURCE_PENALTY),
        }
        candidate.features = {name: round(value, 4) for name, value in features.items()}
        raw = (
            (0.8 - 0.4 * trust) * features["profile"]
            + 0.4 * features["liked"]
            - 0.5 * features["disliked"]
            + 0.12 * features["coverage"]
            + 0.05 * features["freshness"]
            - features["source_penalty"]
        )
        candidate.preliminary = round(min(max(raw, 0.0), 1.0), 4)
    return sorted(candidates, key=lambda candidate: candidate.preliminary, reverse=True)


def best_per_story(ranked: Sequence[Candidate]) -> list[Candidate]:
    stories: defaultdict[int, list[Candidate]] = defaultdict(list)
    for candidate in ranked:
        stories[candidate.story_id].append(candidate)
    chosen = []
    for articles in stories.values():
        best = max(article.preliminary for article in articles)
        close = [article for article in articles if article.preliminary >= best - REPRESENTATIVE_MARGIN]
        representative = max(close, key=lambda article: min(article.text_length, FULL_TEXT))
        representative.preliminary = best
        chosen.append(representative)
    return sorted(chosen, key=lambda candidate: candidate.preliminary, reverse=True)


def by_topic(ranked: Sequence[Candidate]) -> Iterator[Candidate]:
    count = max((len(candidate.relevance) for candidate in ranked), default=0)
    queues = []
    for topic in range(count):
        relevant = [item for item in ranked if len(item.relevance) > topic and item.relevance[topic] > 0]
        relevant.sort(key=lambda item: (float(item.relevance[topic]), item.preliminary), reverse=True)
        queues.append(relevant)
    for row in zip_longest(*queues):
        yield from (candidate for candidate in row if candidate)


def shortlist(ranked: Sequence[Candidate], limit: int = MAX_CANDIDATES) -> list[Candidate]:
    per_source = max(int(limit * MAX_SOURCE_SHARE), 1)
    taken: Counter[int] = Counter()
    chosen: dict[int, Candidate] = {}
    best_overall = ranked[: limit // 3]
    for candidate in chain(best_overall, by_topic(ranked), ranked):
        if len(chosen) == limit:
            break
        if candidate.article_id not in chosen and taken[candidate.source_id] < per_source:
            taken[candidate.source_id] += 1
            chosen[candidate.article_id] = candidate
    return sorted(chosen.values(), key=lambda candidate: candidate.preliminary, reverse=True)


def major_events(ranked: Sequence[Candidate], limit: int = MAX_EVENTS) -> list[Candidate]:
    widely_covered = [candidate for candidate in ranked if candidate.coverage > 1]
    widely_covered.sort(key=lambda candidate: candidate.coverage, reverse=True)
    return widely_covered[:limit]
