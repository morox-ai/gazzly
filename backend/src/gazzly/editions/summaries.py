from collections.abc import Sequence

from sqlalchemy import update

from gazzly.db import SessionFactory
from gazzly.ingest.items import collapse, detect_language
from gazzly.llm.codex import LanguageModel
from gazzly.llm.prompts import Summaries, summary_prompt
from gazzly.models import Article

BATCH = 25
TEXT_LENGTH = 2500
MIN_LENGTH = 30
MAX_LENGTH = 320


def is_usable(summary: str, language: str) -> bool:
    return MIN_LENGTH <= len(summary) <= MAX_LENGTH and detect_language(summary) == language


def describe(number: int, article: Article) -> dict[str, object]:
    return {
        "id": number,
        "language": article.lang,
        "headline": article.title,
        "text": (article.text or article.excerpt)[:TEXT_LENGTH],
    }


async def ask_for_summaries(model: LanguageModel, articles: Sequence[Article]) -> dict[int, str]:
    numbered = dict(enumerate(articles, start=1))
    prompt = summary_prompt([describe(number, article) for number, article in numbered.items()])
    answer = await model.ask(prompt, Summaries)
    return {
        numbered[row.id].id: summary
        for row in answer.summaries
        if row.id in numbered and is_usable(summary := collapse(row.summary), numbered[row.id].lang)
    }


async def summarize(factory: SessionFactory, model: LanguageModel, articles: Sequence[Article]) -> None:
    pending = [article for article in articles if article.summary is None]
    for start in range(0, len(pending), BATCH):
        batch = pending[start : start + BATCH]
        for _ in range(2):
            if not batch:
                break
            summaries = await ask_for_summaries(model, batch)
            async with factory.begin() as db:
                for article_id, summary in summaries.items():
                    await db.execute(update(Article).where(Article.id == article_id).values(summary=summary))
            batch = [article for article in batch if article.id not in summaries]
