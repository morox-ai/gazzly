import calendar
import io
import re
from datetime import UTC, datetime
from time import struct_time
from typing import Any

import feedparser

from gazzly.exceptions import ParseError
from gazzly.ingest.items import EXCERPT_LENGTH, Item, Listing, plain_text, plain_title, shorten
from gazzly.ingest.urls import resolve_link

PROLOGUE = re.compile(rb"\A(?:\s+|<\?.*?\?>|<!--.*?-->)+", re.DOTALL)
AGGREGATOR_NOISE = re.compile(r"(Article URL|Comments URL|Points|# Comments): \S+")


def to_datetime(value: struct_time | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromtimestamp(calendar.timegm(value), UTC)
    except (ValueError, OverflowError, OSError):
        return None


def parse_entry(entry: Any, base_url: str) -> Item | None:
    link, title = resolve_link(base_url, entry.get("link", "")), plain_title(entry.get("title", ""))
    if link is None or not entry.get("link") or not title:
        return None
    bodies = [entry.get("summary", ""), *(part.get("value", "") for part in entry.get("content", []))]
    texts = [AGGREGATOR_NOISE.sub("", plain_text(body)).strip() for body in bodies]
    longest = max(texts, key=len)
    excerpt = texts[0] or longest
    return Item(
        url=link,
        title=title,
        excerpt="" if excerpt == title else shorten(excerpt),
        text=longest if len(longest) > EXCERPT_LENGTH else None,
        published_at=to_datetime(entry.get("published_parsed") or entry.get("updated_parsed")),
    )


def is_web_page(content: bytes) -> bool:
    head = PROLOGUE.sub(b"", content[:5000].removeprefix(b"\xef\xbb\xbf"), count=1).lower()
    return head.startswith((b"<html", b"<!doctype html"))


def parse_feed(content: bytes, url: str, encoding: str | None = None) -> Listing:
    if is_web_page(content):
        raise ParseError(f"{url} is a web page")
    headers = {"content-location": url}
    if encoding:
        headers["content-type"] = f"application/xml; charset={encoding}"
    try:
        parsed = feedparser.parse(io.BytesIO(content), response_headers=headers)
    except Exception as err:
        raise ParseError(f"{url} is a damaged feed") from err
    if not parsed.get("version"):
        raise ParseError(f"{url} is not a feed")
    items = [item for entry in parsed.entries if (item := parse_entry(entry, url))]
    return Listing(title=plain_title(parsed.feed.get("title", "")), items=items)
