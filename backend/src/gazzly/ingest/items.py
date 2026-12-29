import re
from dataclasses import dataclass
from datetime import datetime
from html import unescape

from gazzly.exceptions import ParseError
from gazzly.ingest.markup import inner_text, parse_html, remove_nodes

EXCERPT_LENGTH = 1000
INLINE_TAGS = re.compile(
    r"</?(?:a|abbr|b|br|cite|code|del|div|em|font|i|img|ins|mark|p|q|s|small|span|strong|sub|sup|u)"
    r"(?:\s+[\w-]+\s*=[^>]*)?\s*/?>",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class Item:
    url: str
    title: str
    excerpt: str = ""
    text: str | None = None
    published_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class Listing:
    title: str
    items: list[Item]


def collapse(value: str) -> str:
    return re.sub(r"[\s\x00]+", " ", value).strip()


def plain_text(markup: str) -> str:
    if "<" not in markup and "&" not in markup:
        return collapse(markup)
    try:
        tree = parse_html(f"<div>{markup}</div>", "feed entry")
    except ParseError:
        return ""
    remove_nodes(tree, "//script|//style")
    return inner_text(tree)


def plain_title(markup: str) -> str:
    return collapse(unescape(INLINE_TAGS.sub("", markup)))


def shorten(value: str, length: int = EXCERPT_LENGTH) -> str:
    return value if len(value) <= length else value[:length].rsplit(" ", 1)[0]


def detect_language(value: str) -> str:
    cyrillic = len(re.findall(r"[а-яё]", value, re.IGNORECASE))
    latin = len(re.findall(r"[a-z]", value, re.IGNORECASE))
    return "ru" if cyrillic > latin * 0.5 else "en"
