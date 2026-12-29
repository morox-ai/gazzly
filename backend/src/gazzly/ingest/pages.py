from dataclasses import dataclass
from datetime import UTC, datetime, time
from urllib.parse import urlsplit

from lxml import html
from trafilatura import bare_extraction
from trafilatura.settings import Document

from gazzly.exceptions import ParseError
from gazzly.ingest.items import Item, Listing, collapse
from gazzly.ingest.markup import inner_text, parse_html, remove_nodes, select_nodes, select_strings
from gazzly.ingest.urls import canonicalize, resolve_link, site_of

MAX_LINKS = 40
MIN_LINK_TEXT = 20
MIN_SECTION_LINKS = 3
NAVIGATION = "//nav|//footer|//header//ul|//script|//style|//*[@role='navigation']"


@dataclass(frozen=True, slots=True)
class PageContent:
    title: str
    text: str
    published_at: datetime | None


def read_day(value: str | None, now: datetime) -> datetime | None:
    if not value:
        return None
    try:
        day = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None
    return min(datetime.combine(day, time(12), UTC), now)


def extract_content(markup: str, url: str) -> PageContent:
    try:
        document = bare_extraction(
            markup,
            url=url,
            with_metadata=True,
            include_comments=False,
            date_extraction_params={"extensive_search": False},
        )
    except Exception as err:
        raise ParseError(f"{url} could not be read") from err
    if not isinstance(document, Document):
        raise ParseError(f"{url} has no readable text")
    return PageContent(
        title=collapse(document.title or ""),
        text=(document.text or "").strip(),
        published_at=read_day(document.date, datetime.now(UTC)),
    )


def page_title(tree: html.HtmlElement) -> str:
    names = select_strings(tree, "//meta[@property='og:site_name']/@content") or select_strings(
        tree, "//title/text()"
    )
    return collapse(names[0]) if names else ""


def base_of(tree: html.HtmlElement, url: str) -> str:
    declared = select_strings(tree, "//base/@href")
    return (resolve_link(url, declared[0]) if declared else None) or url


def find_feed_links(markup: str, url: str, xpath: str) -> list[str]:
    tree = parse_html(markup, url)
    base = base_of(tree, url)
    links = []
    for node in select_nodes(tree, xpath):
        href = node.get("href", "")
        link = resolve_link(base, href)
        if href and link and "comment" not in f"{node.get('title', '')} {href}".lower():
            links.append(link)
    return list(dict.fromkeys(links))


def declared_feeds(markup: str, url: str) -> list[str]:
    return find_feed_links(
        markup, url, "//link[contains(@type, 'rss+xml') or contains(@type, 'atom+xml')][@href]"
    )


def linked_feeds(markup: str, url: str) -> list[str]:
    return find_feed_links(
        markup, url, "//a[contains(@href, 'rss') or contains(@href, 'atom.xml') or contains(@href, '/feed')]"
    )


def looks_like_article(path: str) -> bool:
    slug = path.rstrip("/").rsplit("/", 1)[-1]
    return slug.count("-") >= 2 or slug.count("_") >= 2 or any(char.isdigit() for char in slug) or "." in slug


def parse_listing(markup: str, url: str) -> Listing:
    tree = parse_html(markup, url)
    title, base = page_title(tree), base_of(tree, url)
    remove_nodes(tree, NAVIGATION)
    found: dict[str, Item] = {}
    for anchor in select_nodes(tree, "//a[@href]"):
        link = resolve_link(base, anchor.get("href", ""))
        label = inner_text(anchor)
        if (
            link
            and site_of(link) == site_of(url)
            and len(label) >= MIN_LINK_TEXT
            and canonicalize(link) != canonicalize(url)
            and looks_like_article(urlsplit(link).path)
        ):
            found.setdefault(canonicalize(link), Item(url=link, title=label))
    items = list(found.values())
    section = urlsplit(url).path.rstrip("/") + "/"
    inside = [item for item in items if urlsplit(item.url).path.startswith(section)]
    if len(inside) >= MIN_SECTION_LINKS:
        items = inside
    return Listing(title=title, items=items[:MAX_LINKS])
