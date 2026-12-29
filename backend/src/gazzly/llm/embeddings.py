import asyncio
import math
from collections.abc import Sequence
from typing import Protocol

import httpx
from pydantic import BaseModel, ValidationError

from gazzly.exceptions import EmbeddingError, RejectedInputError
from gazzly.models import EMBEDDING_DIMENSIONS
from gazzly.settings import Settings

URL = "https://openrouter.ai/api/v1/embeddings"
ATTEMPTS = 3
REJECTED_STATUSES = {400, 413, 422}


class EmbeddingRow(BaseModel):
    index: int
    embedding: list[float]


class EmbeddingUsage(BaseModel):
    total_tokens: int = 0


class EmbeddingResponse(BaseModel):
    data: list[EmbeddingRow]
    usage: EmbeddingUsage = EmbeddingUsage()


class Embedder(Protocol):
    @property
    def model(self) -> str: ...

    async def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


def fit(vector: Sequence[float]) -> list[float]:
    if len(vector) < EMBEDDING_DIMENSIONS:
        raise EmbeddingError(f"expected {EMBEDDING_DIMENSIONS} dimensions, got {len(vector)}")
    head = vector[:EMBEDDING_DIMENSIONS]
    norm = math.hypot(*head)
    if not math.isfinite(norm) or norm == 0:
        raise RejectedInputError("the model returned an unusable vector")
    return [value / norm for value in head]


class OpenRouterEmbedder:
    def __init__(self, settings: Settings, http: httpx.AsyncClient, pause: float = 2) -> None:
        self._settings = settings
        self._http = http
        self._pause = pause
        self.tokens = 0

    @property
    def model(self) -> str:
        return self._settings.embedding_model

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        try:
            result = EmbeddingResponse.model_validate_json(await self._request(texts))
        except ValidationError as err:
            raise EmbeddingError("OpenRouter returned an unexpected answer") from err
        rows = sorted(result.data, key=lambda row: row.index)
        if [row.index for row in rows] != list(range(len(texts))):
            raise EmbeddingError("OpenRouter returned an incomplete answer")
        self.tokens += result.usage.total_tokens
        return [fit(row.embedding) for row in rows]

    async def _request(self, texts: Sequence[str]) -> bytes:
        payload = {"model": self.model, "input": list(texts), "dimensions": EMBEDDING_DIMENSIONS}
        key = self._settings.openrouter_api_key.get_secret_value()
        problem = ""
        for attempt in range(ATTEMPTS):
            if attempt:
                await asyncio.sleep(self._pause * 2 ** (attempt - 1))
            try:
                response = await self._http.post(
                    URL, json=payload, headers={"Authorization": f"Bearer {key}"}, timeout=60
                )
            except httpx.HTTPError as err:
                problem = type(err).__name__
                continue
            if response.is_success:
                return response.content
            problem = f"status {response.status_code}"
            if response.status_code in REJECTED_STATUSES:
                raise RejectedInputError(f"OpenRouter rejected the text: {problem}")
            if response.status_code != httpx.codes.TOO_MANY_REQUESTS and response.status_code < 500:
                break
        raise EmbeddingError(f"OpenRouter request failed: {problem}")
