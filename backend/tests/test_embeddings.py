import json
import math

import httpx
import pytest
from pydantic import SecretStr

from gazzly.exceptions import EmbeddingError
from gazzly.llm.embeddings import OpenRouterEmbedder
from gazzly.models import EMBEDDING_DIMENSIONS
from gazzly.settings import Settings


async def embed(settings: Settings, answers: list[httpx.Response], texts: list[str]) -> list[list[float]]:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer test-key"
        body = json.loads(request.content)
        assert body == {"model": settings.embedding_model, "input": texts, "dimensions": EMBEDDING_DIMENSIONS}
        return answers.pop(0)

    configured = settings.model_copy(update={"openrouter_api_key": SecretStr("test-key")})
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        vectors = await OpenRouterEmbedder(configured, http, pause=0).embed(texts)
    assert answers == []
    return vectors


def answer(*rows: tuple[int, list[float]]) -> httpx.Response:
    return httpx.Response(200, json={"data": [{"index": i, "embedding": vector} for i, vector in rows]})


async def test_vectors_are_ordered_cut_and_normalized(settings: Settings) -> None:
    full = answer((1, [0.0, 3.0] + [1.0] * 4094), (0, [2.0] + [0.0] * 4095))
    first, second = await embed(settings, [full], ["a", "b"])
    assert first[0] == 1.0
    assert len(second) == EMBEDDING_DIMENSIONS
    assert math.hypot(*second) == pytest.approx(1)


async def test_temporary_errors_are_retried(settings: Settings) -> None:
    good = answer((0, [1.0] * EMBEDDING_DIMENSIONS))
    answers = [httpx.Response(429), httpx.Response(503), good]
    assert len(await embed(settings, answers, ["a"])) == 1


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401),
        httpx.Response(200, json={"error": "nope"}),
        answer(),
        answer((0, [1.0] * 10)),
        answer((0, [0.0] * EMBEDDING_DIMENSIONS)),
    ],
)
async def test_unusable_answers_are_errors(settings: Settings, response: httpx.Response) -> None:
    with pytest.raises(EmbeddingError):
        await embed(settings, [response], ["a"])
