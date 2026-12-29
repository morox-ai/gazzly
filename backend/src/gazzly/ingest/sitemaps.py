from datetime import UTC, datetime

from lxml import etree

from gazzly.exceptions import ParseError
from gazzly.ingest.items import Item, collapse
from gazzly.ingest.urls import resolve_link

OLDEST = datetime.min.replace(tzinfo=UTC)
NAMESPACES = {
    "s": "http://www.sitemaps.org/schemas/sitemap/0.9",
    "n": "http://www.google.com/schemas/sitemap-news/0.9",
}


def parse_xml(content: bytes, url: str) -> etree._Element:
    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=True)
    try:
        root = etree.fromstring(content, parser)
    except (etree.XMLSyntaxError, ValueError) as err:
        raise ParseError(f"{url} is not a sitemap") from err
    if root is None:
        raise ParseError(f"{url} is not a sitemap")
    return root


def parse_moment(value: str) -> datetime | None:
    try:
        moment = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def newest_news_sitemaps(content: bytes, url: str) -> list[str]:
    found = []
    for node in parse_xml(content, url).findall("s:sitemap", NAMESPACES):
        link = resolve_link(url, node.findtext("s:loc", "", NAMESPACES))
        if link and "news" in f"{url} {link}".lower():
            found.append((parse_moment(node.findtext("s:lastmod", "", NAMESPACES)) or OLDEST, link))
    return [link for _, link in sorted(found, key=lambda pair: pair[0], reverse=True)]


def parse_news_sitemap(content: bytes, url: str) -> list[Item]:
    items = []
    for node in parse_xml(content, url).findall("s:url", NAMESPACES):
        link = resolve_link(url, node.findtext("s:loc", "", NAMESPACES))
        title = collapse(node.findtext("n:news/n:title", "", NAMESPACES))
        if link and title:
            date = node.findtext("n:news/n:publication_date", "", NAMESPACES)
            items.append(Item(url=link, title=title, published_at=parse_moment(date)))
    return items
