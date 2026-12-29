import asyncio
import zlib
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from gazzly.exceptions import FetchError, ParseError
from gazzly.ingest.feeds import parse_feed
from gazzly.ingest.fetcher import MAX_BYTES, Fetcher, Page
from gazzly.ingest.items import Item, Listing
from gazzly.ingest.pages import declared_feeds, linked_feeds, parse_listing
from gazzly.ingest.sitemaps import newest_news_sitemaps, parse_news_sitemap
from gazzly.ingest.urls import has_scheme, normalize_address, resolve_link, site_of
from gazzly.models import SourceKind

FEED_NAMES = ("rss", "feed", "rss.xml", "feed.xml", "atom.xml", "index.xml")
SITEMAP_PATHS = ("/news-sitemap.xml", "/sitemap-news.xml", "/sitemap_news.xml")
MAX_FEED_LINKS = 6
MAX_SITEMAPS = 6
MAX_NESTED_SITEMAPS = 2
MIN_LISTING_ITEMS = 3
PROBE_TIMEOUT = 13

type Found = tuple[Page, Listing]


@dataclass(frozen=True, slots=True)
class DiscoveredSource:
    kind: SourceKind
    url: str
    site: str
    title: str
    items: list[Item]


def unpack(content: bytes) -> bytes:
    if not content.startswith(b"\x1f\x8b"):
        return content
    try:
        return zlib.decompressobj(zlib.MAX_WBITS | 16).decompress(content, MAX_BYTES)
    except zlib.error as err:
        raise ParseError("the sitemap archive is damaged") from err


async def within[T](limit: float, work: Awaitable[T]) -> T | None:
    try:
        async with asyncio.timeout(limit):
            return await work
    except TimeoutError:
        return None


async def try_page(fetcher: Fetcher, url: str) -> Page | None:
    try:
        return await fetcher.get(url)
    except FetchError:
        return None


async def read_sitemap(fetcher: Fetcher, page: Page) -> list[Item]:
    content = unpack(page.content)
    if items := await asyncio.to_thread(parse_news_sitemap, content, page.url):
        return items
    nested = await asyncio.to_thread(newest_news_sitemaps, content, page.url)
    answered = False
    for link in nested[:MAX_NESTED_SITEMAPS]:
        try:
            child = await fetcher.get(link)
            items += await asyncio.to_thread(parse_news_sitemap, unpack(child.content), child.url)
            answered = True
        except (FetchError, ParseError):
            continue
    if nested and not answered:
        raise FetchError(f"no sitemap listed in {page.url} could be read", temporary=True)
    return items


async def read_listing(fetcher: Fetcher, page: Page, kind: SourceKind) -> Listing:
    match kind:
        case SourceKind.RSS:
            return await asyncio.to_thread(parse_feed, page.content, page.url, page.encoding)
        case SourceKind.SITEMAP:
            return Listing(title="", items=await read_sitemap(fetcher, page))
        case SourceKind.HTML:
            return await asyncio.to_thread(parse_listing, page.text, page.url)


async def probe(fetcher: Fetcher, url: str, kind: SourceKind) -> Found | None:
    page = await try_page(fetcher, url)
    if page is None:
        return None
    try:
        listing = await read_listing(fetcher, page, kind)
    except (FetchError, ParseError):
        return None
    return (page, listing) if listing.items else None


async def first_found(fetcher: Fetcher, urls: Sequence[str], kind: SourceKind) -> Found | None:
    async def attempt(url: str) -> Found | None:
        return await within(PROBE_TIMEOUT, probe(fetcher, url, kind))

    async with asyncio.TaskGroup() as group:
        tasks = [group.create_task(attempt(url)) for url in dict.fromkeys(urls)]
    return next((found for task in tasks if (found := task.result())), None)


async def find_news_sitemap(fetcher: Fetcher, url: str) -> Found | None:
    robots = await within(PROBE_TIMEOUT / 2, try_page(fetcher, urljoin(url, "/robots.txt")))
    lines = robots.text.splitlines() if robots else []
    declared = [line.split(":", 1)[1] for line in lines if line.lower().startswith("sitemap:")]
    links = [link for path in (*declared, *SITEMAP_PATHS) if (link := resolve_link(url, path))]
    links.sort(key=lambda link: "news" not in link.lower())
    return await first_found(fetcher, links[:MAX_SITEMAPS], SourceKind.SITEMAP)


async def list_links(fetcher: Fetcher, home: Page | None) -> Found | None:
    found = await parse_page(fetcher, home) if home else None
    return found if found and len(found[1].items) >= MIN_LISTING_ITEMS else None


async def parse_page(fetcher: Fetcher, page: Page) -> Found | None:
    try:
        return page, await read_listing(fetcher, page, SourceKind.HTML)
    except ParseError:
        return None


def feeds_on(page: Page | None, find: Callable[[str, str], list[str]]) -> list[str]:
    if page is None:
        return []
    try:
        return find(page.text, page.url)[:MAX_FEED_LINKS]
    except ParseError:
        return []


async def read_direct_feed(fetcher: Fetcher, page: Page) -> Found | None:
    try:
        listing = await read_listing(fetcher, page, SourceKind.RSS)
    except ParseError:
        return None
    if not listing.items:
        raise ParseError(f"{page.url} is a feed without entries")
    return page, listing


async def discover(fetcher: Fetcher, address: str) -> DiscoveredSource:
    try:
        return await discover_url(fetcher, normalize_address(address))
    except FetchError:
        if has_scheme(address):
            raise
        return await discover_url(fetcher, normalize_address(address, default_scheme="http"))


async def discover_url(fetcher: Fetcher, url: str) -> DiscoveredSource:
    site = site_of(url)

    def describe(kind: SourceKind, found: Found) -> DiscoveredSource:
        page, listing = found
        return DiscoveredSource(kind, page.url, site, listing.title or site, listing.items)

    home = await within(PROBE_TIMEOUT, try_page(fetcher, url))
    if home and (feed := await read_direct_feed(fetcher, home)):
        return describe(SourceKind.RSS, feed)

    base = home.url if home else url
    section = urlsplit(url).path.strip("/")
    declared, linked = feeds_on(home, declared_feeds), feeds_on(home, linked_feeds)
    near = [f"{url.split('?')[0].rstrip('/')}/{name}" for name in FEED_NAMES] if section else []
    root = [*linked, *(urljoin(base, f"/{name}") for name in FEED_NAMES)]

    if section:
        if feed := await first_found(fetcher, [*declared, *near], SourceKind.RSS):
            return describe(SourceKind.RSS, feed)
        if links := await list_links(fetcher, home):
            return describe(SourceKind.HTML, links)
    if feed := await first_found(fetcher, [*declared, *root], SourceKind.RSS):
        return describe(SourceKind.RSS, feed)
    if sitemap := await find_news_sitemap(fetcher, base):
        return describe(SourceKind.SITEMAP, sitemap)
    if links := await list_links(fetcher, home):
        return describe(SourceKind.HTML, links)
    if home:
        raise ParseError(f"no news found on {site}")
    raise FetchError(f"{site} does not answer or blocks automated readers")
