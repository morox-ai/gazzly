from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from gazzly.ranking.scoring import Candidate

THRESHOLD = 60
MAX_ITEMS = 30
MAX_CONTENDERS = 50
MAX_EXPLORATION = 2
EXPLORATION_FLOOR = 55
PRELIMINARY_WEIGHT = 25
NEUTRAL_PRELIMINARY = 0.4
SIMILARITY_FLOOR = 0.6
MAX_REPETITION_PENALTY = 25
FREE_ITEMS_PER_SOURCE = 3
CROWDING_PENALTY = 2.5


@dataclass(frozen=True, slots=True)
class Selected:
    candidate: Candidate
    score: float
    is_exploration: bool = False


@dataclass(frozen=True, slots=True)
class Judgement:
    score: int
    is_adjacent: bool
    same_event_as: int | None = None


def blend(candidate: Candidate, judgement: Judgement) -> float:
    return judgement.score + PRELIMINARY_WEIGHT * (candidate.preliminary - NEUTRAL_PRELIMINARY)


def repetition_penalty(candidate: Candidate, chosen: Sequence[Selected]) -> float:
    closest = max((float(candidate.vector @ item.candidate.vector) for item in chosen), default=0)
    excess = max(closest - SIMILARITY_FLOOR, 0) / (1 - SIMILARITY_FLOOR)
    return MAX_REPETITION_PENALTY * excess


def is_repetition(candidate: Candidate, chosen: Sequence[Selected]) -> bool:
    return repetition_penalty(candidate, chosen) >= MAX_REPETITION_PENALTY / 2


def crowding_penalty(candidate: Candidate, chosen: Sequence[Selected]) -> float:
    present = sum(item.candidate.source_id == candidate.source_id for item in chosen)
    return CROWDING_PENALTY * max(present - FREE_ITEMS_PER_SOURCE + 1, 0)


def penalty(candidate: Candidate, chosen: Sequence[Selected]) -> float:
    return repetition_penalty(candidate, chosen) + crowding_penalty(candidate, chosen)


def contenders(candidates: Sequence[Candidate], judgements: Mapping[int, Judgement]) -> list[Candidate]:
    judged = [item for item in candidates if item.article_id in judgements]
    base = {item.article_id: blend(item, judgements[item.article_id]) for item in judged}
    judged.sort(key=lambda item: base[item.article_id], reverse=True)
    strong = [item for item in judged if base[item.article_id] >= THRESHOLD][:MAX_CONTENDERS]
    return strong if len(strong) > 1 else []


def merge_events(
    candidates: Sequence[Candidate], judgements: Mapping[int, Judgement], base: Mapping[int, float]
) -> list[Candidate]:
    best: dict[int, Candidate] = {}
    for candidate in sorted(candidates, key=lambda item: base[item.article_id], reverse=True):
        event = judgements[candidate.article_id].same_event_as or candidate.article_id
        best.setdefault(event, candidate)
    return list(best.values())


def select_main(candidates: Sequence[Candidate], judgements: Mapping[int, Judgement]) -> list[Selected]:
    judged = [candidate for candidate in candidates if candidate.article_id in judgements]
    base = {item.article_id: blend(item, judgements[item.article_id]) for item in judged}
    judged = merge_events(judged, judgements, base)
    remaining = [item for item in judged if base[item.article_id] >= THRESHOLD]
    chosen: list[Selected] = []
    while remaining and len(chosen) < MAX_ITEMS:
        scored = [(base[item.article_id] - penalty(item, chosen), item) for item in remaining]
        score, best = max(scored, key=lambda pair: pair[0])
        if score < THRESHOLD:
            break
        chosen.append(Selected(best, round(score, 1)))
        remaining.remove(best)
    taken = {item.candidate.article_id for item in chosen}
    adjacent = [
        item
        for item in judged
        if item.article_id not in taken
        and judgements[item.article_id].is_adjacent
        and judgements[item.article_id].score >= EXPLORATION_FLOOR
    ]
    adjacent.sort(key=lambda item: judgements[item.article_id].score, reverse=True)
    explored: list[Selected] = []
    for item in adjacent:
        if len(explored) == MAX_EXPLORATION or len(chosen) + len(explored) == MAX_ITEMS:
            break
        if not is_repetition(item, [*chosen, *explored]):
            explored.append(Selected(item, round(base[item.article_id], 1), is_exploration=True))
    return [*chosen, *explored]
