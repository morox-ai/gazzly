from collections.abc import Collection
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from gazzly.editions.builder import join_groups
from gazzly.models import EMBEDDING_DIMENSIONS, DownReason, Vote
from gazzly.ranking.onboarding import spread
from gazzly.ranking.scoring import (
    Candidate,
    Matrix,
    Signal,
    Taste,
    Vector,
    best_per_story,
    major_events,
    score_candidates,
    shortlist,
)
from gazzly.ranking.selection import (
    MAX_ITEMS,
    NEUTRAL_PRELIMINARY,
    Judgement,
    select_main,
)
from gazzly.ranking.taste import split_interests

NOW = datetime(2026, 12, 25, 19, tzinfo=UTC)
SPACE, SPORT, LAW = 0, 1, 2


def topic(axis: int, noise: int = 0) -> Vector:
    vector = np.zeros(EMBEDDING_DIMENSIONS, dtype=np.float32)
    vector[axis] = 1
    if noise:
        vector[10 + noise] = 0.4
    return vector / np.linalg.norm(vector)


def candidate(number: int, axis: int, source: int = 1, **changes: object) -> Candidate:
    values = {"story_id": number, "published_at": NOW, **changes}
    return Candidate(article_id=number, source_id=source, vector=topic(axis, number), **values)  # ty: ignore


def signal(axis: int, vote: Vote, reason: DownReason | None = None, days: int = 0, source: int = 9) -> Signal:
    return Signal(topic(axis), source, vote, reason, NOW - timedelta(days=days))


def topics(*axes: int, language: str = "en") -> dict[str, Matrix]:
    return {language: np.stack([topic(axis) for axis in axes])}


def order(candidates: list[Candidate], *axes: int) -> list[int]:
    ranked = score_candidates(candidates, Taste(topics(*axes), ()), NOW)
    return [item.article_id for item in ranked]


def test_profile_decides_before_reactions() -> None:
    assert order([candidate(1, SPORT), candidate(2, SPACE)], SPACE) == [2, 1]


def test_likes_raise_and_dislikes_lower_topics() -> None:
    items = [candidate(1, SPORT), candidate(2, SPACE), candidate(3, LAW)]
    signals = [signal(SPACE, Vote.UP), signal(SPORT, Vote.DOWN, DownReason.NOT_MY_TOPIC)]
    ranked = score_candidates(items, Taste({}, signals), NOW)
    scores = {item.article_id: item.features["liked"] - item.features["disliked"] for item in ranked}
    assert ranked[0].article_id == 2
    assert scores[1] < scores[3] < scores[2]


def test_already_known_does_not_hurt_the_topic() -> None:
    items = [candidate(1, SPACE)]
    ranked = score_candidates(items, Taste({}, [signal(SPACE, Vote.DOWN, DownReason.ALREADY_KNOWN)]), NOW)
    assert ranked[0].features["disliked"] == 0


def test_weak_story_hurts_the_source_and_not_the_topic() -> None:
    items = [candidate(1, SPACE, source=1), candidate(2, SPACE, source=2)]
    ranked = score_candidates(items, Taste({}, [signal(SPACE, Vote.DOWN, DownReason.WEAK, source=1)]), NOW)
    assert [item.article_id for item in ranked] == [2, 1]
    assert ranked[0].features["disliked"] == ranked[1].features["disliked"] == 0


def test_unexplained_dislike_and_old_reactions_weigh_less() -> None:
    def disliked(reason: DownReason | None, days: int) -> float:
        taste = Taste({}, [signal(SPACE, Vote.DOWN, reason, days)])
        return score_candidates([candidate(1, SPACE)], taste, NOW)[0].features["disliked"]

    full = disliked(DownReason.NOT_MY_TOPIC, 0)
    assert 0.45 < disliked(None, 0) / full < 0.55
    assert 0.45 < disliked(DownReason.NOT_MY_TOPIC, 45) / full < 0.55


def test_story_is_represented_by_the_fullest_close_article() -> None:
    short = candidate(1, SPACE, story_id=7, text_length=200)
    full = candidate(2, SPACE, story_id=7, text_length=2500)
    distant = candidate(3, SPACE, story_id=7, text_length=9000)
    short.preliminary, full.preliminary, distant.preliminary = 0.9, 0.8, 0.3
    [chosen] = best_per_story([short, full, distant])
    assert (chosen.article_id, chosen.preliminary) == (2, 0.9)


def test_one_source_cannot_fill_the_shortlist() -> None:
    ranked = [candidate(n, SPACE, source=1) for n in range(1, 50)] + [candidate(99, SPACE, source=2)]
    chosen = shortlist(ranked, limit=20)
    assert sum(item.source_id == 1 for item in chosen) == 8
    assert 99 in {item.article_id for item in chosen}


def judged(candidates: list[Candidate], scores: list[int], adjacent: Collection[int] = ()) -> list[int]:
    for item in candidates:
        item.preliminary = NEUTRAL_PRELIMINARY
    judgements = {
        item.article_id: Judgement(score, item.article_id in adjacent)
        for item, score in zip(candidates, scores, strict=True)
    }
    return [item.candidate.article_id for item in select_main(candidates, judgements)]


def test_only_relevant_news_is_selected() -> None:
    items = [candidate(1, SPACE), candidate(2, SPORT), candidate(3, LAW)]
    assert judged(items, [95, 20, 75]) == [1, 3]


def test_quiet_day_gives_an_empty_selection() -> None:
    assert judged([candidate(1, SPACE), candidate(2, SPORT)], [10, 20]) == []


def test_near_duplicates_are_pushed_out() -> None:
    items = [candidate(1, SPACE), candidate(2, SPACE), candidate(3, LAW)]
    assert judged(items, [90, 72, 70]) == [1, 3]


def test_a_few_adjacent_stories_are_added_last() -> None:
    items = [candidate(n, axis) for n, axis in enumerate(range(5), start=1)]
    assert judged(items, [90, 57, 56, 58, 50], adjacent={2, 3, 4, 5}) == [1, 4, 2]


def test_selection_is_limited() -> None:
    items = [candidate(n, n + 400, source=n) for n in range(1, 60)]
    assert len(judged(items, [90] * 59)) == MAX_ITEMS


def test_one_source_does_not_crowd_the_edition() -> None:
    items = [candidate(n, n + 400, source=1) for n in range(1, 20)] + [candidate(99, 500, source=2)]
    chosen = judged(items, [75] * 19 + [70])
    assert 99 in chosen
    assert len(chosen) < 12


def test_every_topic_counts_and_uses_its_own_language() -> None:
    items = [candidate(1, SPACE), candidate(2, LAW), candidate(3, LAW, language="ru"), candidate(4, SPORT)]
    taste = Taste(topics(SPACE, LAW) | topics(LAW, language="ru"), ())
    relevant = {item.article_id for item in score_candidates(items, taste, NOW) if item.features["profile"]}
    assert relevant == {1, 2, 3}


def test_rare_topic_reaches_the_shortlist() -> None:
    crowd = [candidate(n, SPACE, source=n) for n in range(1, 80)]
    rare = candidate(99, LAW, source=99)
    rare.vector = (topic(LAW) * 0.45 + topic(SPORT) * 0.89).astype(np.float32)
    ranked = score_candidates([*crowd, rare], Taste(topics(SPACE, LAW), ()), NOW)
    assert ranked[-1].article_id == 99
    assert 99 in {item.article_id for item in shortlist(ranked, limit=20)}


def test_widely_covered_events_are_always_considered() -> None:
    ranked = [candidate(1, SPACE), candidate(2, SPORT, coverage=2), candidate(3, LAW, coverage=5)]
    assert [item.article_id for item in major_events(ranked)] == [3, 2]


def test_onboarding_sample_covers_different_topics() -> None:
    vectors = np.stack([topic(SPACE, n) for n in range(1, 6)] + [topic(SPORT), topic(LAW)])
    assert {5, 6} <= set(spread(vectors, 3))
    assert spread(np.zeros((0,)), 3) == []


def test_missing_topics_are_neutral() -> None:
    item = candidate(1, SPACE, published_at=NOW - timedelta(hours=48))
    [scored] = score_candidates([item], Taste({}, ()), NOW)
    assert [chosen.score for chosen in select_main([scored], {1: Judgement(62, False)})] == [62]


def test_closeness_nudges_the_model_score() -> None:
    near, far = candidate(1, SPACE), candidate(2, SPORT)
    near.preliminary, far.preliminary = 0.8, 0.0
    judgements = {1: Judgement(55, False), 2: Judgement(65, False)}
    assert [item.candidate.article_id for item in select_main([near, far], judgements)] == [1]


def test_rejected_repeat_does_not_return_as_exploration() -> None:
    items = [candidate(1, SPACE), candidate(2, SPACE), candidate(3, LAW)]
    assert judged(items, [90, 72, 57], adjacent={1, 2, 3}) == [1, 3]


def test_same_event_is_shown_once() -> None:
    items = [candidate(n, axis) for n, axis in ((1, SPACE), (2, SPORT), (3, LAW), (4, 3))]
    for item in items:
        item.preliminary = 0.8
    judgements = {
        1: Judgement(80, False, same_event_as=3),
        2: Judgement(90, False, same_event_as=3),
        3: Judgement(85, True),
        4: Judgement(75, False),
    }
    assert [item.candidate.article_id for item in select_main(items, judgements)] == [2, 4]


def test_silent_reasons_do_not_weaken_interests() -> None:
    known = [signal(SPORT, Vote.DOWN, DownReason.ALREADY_KNOWN) for _ in range(30)]
    plain = score_candidates([candidate(1, SPACE)], Taste(topics(SPACE), ()), NOW)[0].preliminary
    assert score_candidates([candidate(1, SPACE)], Taste(topics(SPACE), known), NOW)[0].preliminary == plain


def test_overlapping_groups_are_one_event() -> None:
    assert join_groups([[1, 2], [2, 1], [4, 5], [3, 2], [], [5]]) == [{1, 2, 3}, {4, 5}]


@pytest.mark.parametrize(
    ("interests", "expected"),
    [
        ("Космос, право. Не интересны спорт, криминал.", ["Космос", "право"]),
        ("Космос, право, но не спорт, криминал", ["Космос", "право"]),
        ("Мне не интересен спорт", []),
        ("Space and law; not sports", ["Space and law"]),
        ("Неандертальцы, новости", ["Неандертальцы", "новости"]),
    ],
)
def test_unwanted_topics_are_never_searched(interests: str, expected: list[str]) -> None:
    assert [topic.russian for topic in split_interests(interests)] == expected
