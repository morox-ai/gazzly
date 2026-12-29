import asyncio
import gzip

import pytest
from conftest import FakeWeb
from test_parsing import FEED

from gazzly.exceptions import FetchError, ParseError
from gazzly.ingest import discovery
from gazzly.ingest.discovery import discover
from gazzly.ingest.fetcher import Fetcher
from gazzly.models import SourceKind

SITEMAP = """<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"
xmlns:n="http://www.google.com/schemas/sitemap-news/0.9"><url><loc>https://news.test/a</loc>
<n:news><n:title>From the sitemap</n:title></n:news></url></urlset>"""
LINKS = "".join(f'<a href="/story-number-{n}-here">A long enough headline {n}</a>' for n in range(4))


async def test_feed_address_is_used_directly(web: FakeWeb, fetcher: Fetcher) -> None:
    web.add("https://news.test/custom", FEED)
    found = await discover(fetcher, "news.test/custom")
    assert (found.kind, found.url, found.site) == (SourceKind.RSS, "https://news.test/custom", "news.test")


async def test_feed_is_found_when_home_is_forbidden(web: FakeWeb, fetcher: Fetcher) -> None:
    web.add("https://news.test", status=403)
    web.add("https://news.test/rss", FEED)
    assert (await discover(fetcher, "news.test")).url == "https://news.test/rss"


async def test_broken_declared_feed_does_not_stop_search(web: FakeWeb, fetcher: Fetcher) -> None:
    web.add("https://news.test", '<link type="application/rss+xml" href="/gone"><p>Hello</p>')
    web.add("https://news.test/feed", FEED)
    assert (await discover(fetcher, "news.test")).url == "https://news.test/feed"


async def test_news_sitemap_is_second_choice(web: FakeWeb, fetcher: Fetcher) -> None:
    web.add("https://news.test", LINKS)
    web.add("https://news.test/robots.txt", "User-agent: *\nSitemap: https://news.test/news.xml.gz")
    web.add("https://news.test/news.xml.gz", gzip.compress(SITEMAP.encode()))
    found = await discover(fetcher, "news.test")
    assert (found.kind, found.items[0].title) == (SourceKind.SITEMAP, "From the sitemap")


async def test_page_links_are_last_choice(web: FakeWeb, fetcher: Fetcher) -> None:
    web.add("https://news.test", LINKS)
    found = await discover(fetcher, "news.test")
    assert (found.kind, len(found.items)) == (SourceKind.HTML, 4)


async def test_page_without_news_is_reported(web: FakeWeb, fetcher: Fetcher) -> None:
    web.add("https://news.test", "<p>Hello</p>")
    with pytest.raises(ParseError):
        await discover(fetcher, "news.test")


async def test_silent_site_is_reported(fetcher: Fetcher) -> None:
    with pytest.raises(FetchError):
        await discover(fetcher, "news.test")


async def test_nonsense_address_is_rejected(fetcher: Fetcher) -> None:
    with pytest.raises(ParseError):
        await discover(fetcher, "foo")


async def test_section_is_preferred_to_whole_site(web: FakeWeb, fetcher: Fetcher) -> None:
    posts = "".join(f'<a href="/blog/long-post-number-{n}">A long enough headline {n}</a>' for n in range(3))
    web.add("https://news.test/blog", posts)
    web.add("https://news.test/rss", FEED)
    found = await discover(fetcher, "news.test/blog")
    assert (found.kind, found.url) == (SourceKind.HTML, "https://news.test/blog")
    web.add("https://news.test/blog/feed", FEED)
    assert (await discover(fetcher, "news.test/blog")).url == "https://news.test/blog/feed"


async def test_empty_feed_is_rejected(web: FakeWeb, fetcher: Fetcher) -> None:
    web.add("https://news.test/feed", '<rss version="2.0"><channel><title>Empty</title></channel></rss>')
    with pytest.raises(ParseError):
        await discover(fetcher, "news.test/feed")


async def test_sitemap_index_is_kept_as_the_source(web: FakeWeb, fetcher: Fetcher) -> None:
    namespace = 'xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'
    web.add(
        "https://news.test/news-sitemap.xml",
        f"""<sitemapindex {namespace}>
        <sitemap><loc>https://news.test/news-11.xml</loc><lastmod>2026-11-30</lastmod></sitemap>
        <sitemap><loc>https://news.test/news-10.xml</loc><lastmod>2026-10-30</lastmod></sitemap>
        <sitemap><loc>https://news.test/news-12.xml</loc><lastmod>2026-12-25</lastmod></sitemap>
        </sitemapindex>""",
    )
    for month in (10, 11, 12):
        web.add(f"https://news.test/news-{month}.xml", SITEMAP.replace("From the sitemap", f"Month {month}"))
    found = await discover(fetcher, "news.test")
    assert found.url == "https://news.test/news-sitemap.xml"
    assert [item.title for item in found.items] == ["Month 12", "Month 11"]


async def test_slow_guesses_do_not_hide_page_links(
    web: FakeWeb, fetcher: Fetcher, monkeypatch: pytest.MonkeyPatch
) -> None:
    web.add("https://news.test", LINKS)
    real = discovery.probe

    async def slow_probe(own: Fetcher, url: str, kind: SourceKind) -> discovery.Found | None:
        await asyncio.sleep(5)
        return await real(own, url, kind)

    monkeypatch.setattr(discovery, "probe", slow_probe)
    monkeypatch.setattr(discovery, "PROBE_TIMEOUT", 0.05)
    assert (await discover(fetcher, "news.test")).kind is SourceKind.HTML


async def test_plain_http_site_is_found(web: FakeWeb, fetcher: Fetcher) -> None:
    web.add("http://plain.test", LINKS)
    assert (await discover(fetcher, "plain.test")).url == "http://plain.test"
    with pytest.raises(FetchError):
        await discover(fetcher, "https://plain.test")


async def test_capitalized_scheme_works(web: FakeWeb, fetcher: Fetcher) -> None:
    web.add("https://news.test", LINKS)
    assert (await discover(fetcher, "Https://news.test")).kind is SourceKind.HTML


async def test_empty_home_page_does_not_hide_the_feed(web: FakeWeb, fetcher: Fetcher) -> None:
    web.add("https://news.test", " ")
    web.add("https://news.test/feed", FEED)
    assert (await discover(fetcher, "news.test")).url == "https://news.test/feed"


async def test_broken_nested_sitemap_is_skipped(web: FakeWeb, fetcher: Fetcher) -> None:
    web.add(
        "https://news.test/news-sitemap.xml",
        """<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
        <sitemap><loc>https://news.test/broken.xml</loc></sitemap>
        <sitemap><loc>https://news.test/good.xml</loc></sitemap></sitemapindex>""",
    )
    web.add("https://news.test/broken.xml", b"\x1f\x8bdamaged")
    web.add("https://news.test/good.xml", SITEMAP)
    assert [item.title for item in (await discover(fetcher, "news.test")).items] == ["From the sitemap"]
