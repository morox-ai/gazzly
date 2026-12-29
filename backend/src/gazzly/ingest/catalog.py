from collections.abc import Collection

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from gazzly.ingest.urls import source_key
from gazzly.models import Source, SourceKind

CATALOG = [
    ("techcrunch.com", "TechCrunch", "https://techcrunch.com/feed/"),
    ("theverge.com", "The Verge", "https://www.theverge.com/rss/index.xml"),
    ("arstechnica.com", "Ars Technica", "https://feeds.arstechnica.com/arstechnica/index"),
    ("wired.com", "Wired", "https://www.wired.com/feed/rss"),
    ("technologyreview.com", "MIT Technology Review", "https://www.technologyreview.com/feed/"),
    ("quantamagazine.org", "Quanta Magazine", "https://www.quantamagazine.org/feed/"),
    ("news.ycombinator.com", "Hacker News", "https://hnrss.org/frontpage"),
    ("openai.com", "OpenAI", "https://openai.com/news/rss.xml"),
    ("habr.com", "Хабр", "https://habr.com/ru/rss/articles/"),
    ("nplus1.ru", "N+1", "https://nplus1.ru/rss"),
    ("bbc.com", "BBC", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    ("npr.org", "NPR", "https://feeds.npr.org/1001/rss.xml"),
    ("aljazeera.com", "Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml"),
    ("economist.com", "The Economist", "https://www.economist.com/latest/rss.xml"),
    ("kommersant.ru", "Коммерсантъ", "https://www.kommersant.ru/RSS/news.xml"),
    ("meduza.io", "Медуза", "https://meduza.io/rss/all"),
]


async def sync_catalog(db: AsyncSession, disabled: Collection[str] = ()) -> None:
    active = [entry for entry in CATALOG if entry[0] not in disabled]
    keys = [source_key(url) for _, _, url in active]
    await db.execute(update(Source).where(Source.key.not_in(keys)).values(is_catalog=False))
    for site, title, url in active:
        values = {"url": url, "site": site, "title": title, "kind": SourceKind.RSS, "is_catalog": True}
        await db.execute(
            insert(Source)
            .values(key=source_key(url), **values)
            .on_conflict_do_update(index_elements=[Source.key], set_=values)
        )
