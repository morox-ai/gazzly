from datetime import UTC, datetime
from pathlib import Path

import pytest

from gazzly.exceptions import ParseError
from gazzly.ingest.feeds import parse_feed
from gazzly.ingest.items import detect_language, plain_text
from gazzly.ingest.pages import declared_feeds, extract_content, linked_feeds, parse_listing
from gazzly.ingest.sitemaps import parse_news_sitemap
from gazzly.ingest.urls import canonicalize, is_web_url, site_of, source_key

FEED = """<?xml version="1.0"?><rss version="2.0"><channel><title>News &amp; more</title>
<item><title>First &lt;b&gt;story&lt;/b&gt;</title><link>/a</link>
<description>&lt;p&gt;Lead&lt;/p&gt;&lt;p&gt;Rest&lt;/p&gt;</description>
<pubDate>Fri, 25 Dec 2026 20:01:00 +0300</pubDate></item>
<item><title>No link</title></item>
<item><title>Bad date</title><link>https://news.test/b</link><pubDate>soon</pubDate></item>
</channel></rss>"""


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("HTTPS://News.Test:443/a/?utm_source=x&b=2&a=1#top", "https://news.test/a?a=1&b=2"),
        ("https://news.test/item?id=5", "https://news.test/item?id=5"),
        ("https://news.test/?at_medium=RSS", "https://news.test"),
        ("http://news.test:8080/a", "http://news.test:8080/a"),
        ("https://news.test/list?ref=2&from=x", "https://news.test/list?from=x&ref=2"),
        ("https://news.test/#/story/2", "https://news.test#/story/2"),
    ],
)
def test_canonicalize(url: str, expected: str) -> None:
    assert canonicalize(url) == expected


def test_site_of_drops_www() -> None:
    assert site_of("https://www.news.test/a") == "news.test"


def test_feed_items_are_read() -> None:
    listing = parse_feed(FEED.encode(), "https://news.test/rss")
    first, second = listing.items
    assert listing.title == "News & more"
    assert (first.url, first.title, first.excerpt) == ("https://news.test/a", "First story", "Lead Rest")
    assert first.published_at == datetime(2026, 12, 25, 17, 1, tzinfo=UTC)
    assert second.published_at is None


def test_aggregator_noise_is_removed() -> None:
    feed = FEED.replace(
        "&lt;p&gt;Lead&lt;/p&gt;", "Article URL: https://a.test/ Comments URL: https://b.test/ "
    )
    assert parse_feed(feed.encode(), "https://news.test/rss").items[0].excerpt == "Rest"


def test_web_page_is_not_a_feed() -> None:
    with pytest.raises(ParseError):
        parse_feed(b"<html><body>Hello</body></html>", "https://news.test/")


def test_external_entities_are_ignored() -> None:
    sitemap = b"""<!DOCTYPE x [<!ENTITY secret SYSTEM "file:///etc/passwd">]>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:n="http://www.google.com/schemas/sitemap-news/0.9">
    <url><loc>https://news.test/a</loc><n:news><n:title>Title &secret;</n:title>
    <n:publication_date>2026-12-25</n:publication_date></n:news></url>
    <url><loc>https://news.test/plain</loc></url></urlset>"""
    items = parse_news_sitemap(sitemap, "https://news.test/sitemap.xml")
    assert [(item.url, item.title) for item in items] == [("https://news.test/a", "Title")]
    assert items[0].published_at == datetime(2026, 12, 25, tzinfo=UTC)


def test_comment_feeds_are_skipped() -> None:
    page = """<link rel="alternate" type="application/rss+xml" title="Site Comments Feed" href="/comments">
    <link rel="alternate" type="application/atom+xml" href="/atom.xml"><a href="/rss">RSS</a>"""
    assert declared_feeds(page, "https://news.test/") == ["https://news.test/atom.xml"]
    assert linked_feeds(page, "https://news.test/") == ["https://news.test/rss"]


def test_listing_keeps_article_links_only() -> None:
    page = """<title>Lab</title><nav><a href="/news/very-long-menu-item">A very long menu item here</a></nav>
    <a href="/news/first-big-launch">The first big launch of the year</a>
    <a href="/news/first-big-launch?utm_source=x">The first big launch of the year again</a>
    <a href="/news/second-big-launch">The second big launch of the year</a>
    <a href="/news/third-big-launch">The third big launch of the year</a>
    <a href="/careers/open-roles-2026">All of our currently open roles</a>
    <a href="https://other.test/some-long-story">A story that lives on another site</a>
    <a href="/news/short-one-here">More</a><a href="mailto:a@b.c">Write to our wonderful team</a>"""
    listing = parse_listing(page, "https://lab.test/news")
    assert listing.title == "Lab"
    assert [item.url.rsplit("/", 1)[1] for item in listing.items] == [
        "first-big-launch",
        "second-big-launch",
        "third-big-launch",
    ]


def test_page_text_and_date_are_extracted() -> None:
    paragraph = "The probe looked back at our planet and recorded sunlight on the oceans. " * 6
    page = f"""<html><head><title>Oceans</title>
    <meta property="article:published_time" content="2026-12-20T10:00:00Z">
    </head><body><article><h1>Oceans</h1><p>{paragraph}</p><p>{paragraph}</p></article></body></html>"""
    content = extract_content(page, "https://news.test/a")
    assert "sunlight on the oceans" in content.text
    assert content.published_at == datetime(2026, 12, 20, 12, tzinfo=UTC)


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("Нейросеть Claude нашла вспышку", "ru"),
        ("Dutch court stops Meta", "en"),
        ("Spotify и VPN", "en"),
        ("", "en"),
    ],
)
def test_detect_language(text: str, language: str) -> None:
    assert detect_language(text) == language


def test_plain_text_drops_scripts() -> None:
    assert plain_text("<p>Hi</p><script>alert(1)</script> there &amp; now") == "Hi there & now"


def test_feed_body_is_never_opened_as_a_file(tmp_path: Path) -> None:
    secret = tmp_path / "secret.xml"
    secret.write_text(FEED)
    with pytest.raises(ParseError):
        parse_feed(str(secret).encode(), "https://news.test/rss")


@pytest.mark.parametrize(
    "link",
    [
        "javascript:alert(1)",
        "data:text/html,hi",
        "file:///etc/passwd",
        "https://news.test:abc/a",
        "https://[broken/a",
        "https://news.test/" + "a" * 4000,
    ],
)
def test_unusable_links_are_dropped(link: str) -> None:
    assert not is_web_url(link)
    feed = FEED.replace("<link>/a</link>", f"<link>{link}</link>")
    assert [item.title for item in parse_feed(feed.encode(), "https://news.test/rss").items] == ["Bad date"]
    page = f'<a href="{link}-long-slug-1">A perfectly long headline here</a>'
    assert parse_listing(page, "https://news.test/").items == []


def test_base_tag_is_respected() -> None:
    page = """<base href="/news/"><a href="some-long-slug-1">A perfectly long headline here</a>
    <link type="application/rss+xml" href="rss">"""
    assert parse_listing(page, "https://news.test/").items[0].url == "https://news.test/news/some-long-slug-1"
    assert declared_feeds(page, "https://news.test/") == ["https://news.test/news/rss"]


def test_parser_crash_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    def crash(*_: object, **__: object) -> None:
        raise TypeError("int() argument must be a string")

    monkeypatch.setattr("gazzly.ingest.feeds.feedparser.parse", crash)
    with pytest.raises(ParseError, match="damaged"):
        parse_feed(FEED.encode(), "https://news.test/rss")


def test_page_with_feed_markup_is_not_a_feed() -> None:
    with pytest.raises(ParseError, match="web page"):
        parse_feed(f"<!DOCTYPE html><html><body>{FEED}</body></html>".encode(), "https://news.test/")


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Why List&lt;String&gt; is slow", "Why List<String> is slow"),
        ("Why x &amp;lt; y and a&lt;b matters", "Why x < y and a<b matters"),
        ("The &lt;em class=&quot;x&quot;&gt;real&lt;/em&gt; story", "The real story"),
    ],
)
def test_titles_keep_angle_brackets(title: str, expected: str) -> None:
    feed = FEED.replace("First &lt;b&gt;story&lt;/b&gt;", title)
    assert parse_feed(feed.encode(), "https://news.test/rss").items[0].title == expected


def test_feed_encoding_from_headers_is_used() -> None:
    feed = FEED.replace('<?xml version="1.0"?>', "").replace("Bad date", "Привет мир").encode("windows-1251")
    listing = parse_feed(feed, "https://news.test/rss", "windows-1251")
    assert listing.items[1].title == "Привет мир"


def test_html_inside_a_feed_does_not_confuse_the_parser() -> None:
    feed = FEED.replace("<channel>", "<channel><description><![CDATA[<html>x</html>]]></description>")
    assert len(parse_feed(feed.encode(), "https://news.test/rss").items) == 2


def test_impossible_date_is_ignored() -> None:
    feed = """<feed xmlns="http://www.w3.org/2005/Atom"><title>A</title><entry><title>Far</title>
    <link href="https://news.test/a"/><updated>9999-12-31T23:59:59-05:00</updated></entry></feed>"""
    assert parse_feed(feed.encode(), "https://news.test/atom").items[0].published_at is None


@pytest.mark.parametrize(
    "url", ["https://lab.test", "https://lab.test/", "http://www.lab.test/?utm_source=x"]
)
def test_source_key_ignores_spelling(url: str) -> None:
    assert source_key(url) == "lab.test"
