import httpcore
import pytest
from conftest import FakeWeb

from gazzly.exceptions import FetchError
from gazzly.ingest import fetcher as fetcher_module
from gazzly.ingest.fetcher import Fetcher, PublicNetworkBackend, is_public, open_fetcher


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.8",
        "172.18.0.2",
        "192.168.1.1",
        "169.254.169.254",
        "100.64.0.1",
        "0.0.0.0",
        "224.0.0.1",
        "::1",
        "fd00::1",
        "fe80::1",
        "::ffff:127.0.0.1",
        "::ffff:10.0.0.1",
        "64:ff9b::7f00:1",
        "2002:7f00:1::",
        "fec0::1",
        "::10.0.0.1",
        "::ffff:0:10.0.0.1",
    ],
)
def test_internal_addresses_are_not_public(address: str) -> None:
    assert not is_public(address)


@pytest.mark.parametrize("address", ["8.8.8.8", "2606:4700:4700::1111", "::ffff:8.8.8.8"])
def test_internet_addresses_are_public(address: str) -> None:
    assert is_public(address)


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "2130706433", "0x7f.1"])
async def test_backend_refuses_internal_hosts(host: str) -> None:
    with pytest.raises(httpcore.ConnectError):
        await PublicNetworkBackend().connect_tcp(host, 80)


async def test_backend_refuses_unusual_ports() -> None:
    with pytest.raises(httpcore.ConnectError, match="port 55432"):
        await PublicNetworkBackend().connect_tcp("8.8.8.8", 55432)


@pytest.mark.parametrize(
    "url", ["http://localhost/", "http://127.0.0.1:55432/", "file:///etc/passwd", "ftp://a.b/"]
)
async def test_default_fetcher_refuses_internal_urls(url: str) -> None:
    async with open_fetcher() as fetcher:
        with pytest.raises(FetchError):
            await fetcher.get(url)


async def test_large_answers_are_cut_off(
    web: FakeWeb, fetcher: Fetcher, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fetcher_module, "MAX_BYTES", 10)
    web.add("https://news.test/", "x" * 11)
    with pytest.raises(FetchError, match="larger"):
        await fetcher.get("https://news.test/")


async def test_redirect_loop_is_an_error(web: FakeWeb, fetcher: Fetcher) -> None:
    web.add("https://news.test/", status=302, location="https://news.test/")
    with pytest.raises(FetchError):
        await fetcher.get("https://news.test/")


async def test_declared_charset_is_used(web: FakeWeb, fetcher: Fetcher) -> None:
    body = '<meta charset="windows-1251"><p>Новости</p>'.encode("windows-1251")
    web.add("https://news.test/", body)
    assert "Новости" in (await fetcher.get("https://news.test/")).text


@pytest.mark.parametrize("charset", ["nonsense", "undefined", "idna"])
async def test_odd_charset_does_not_break(web: FakeWeb, fetcher: Fetcher, charset: str) -> None:
    web.add("https://news.test/", f'<meta charset="{charset}"><p>News..{"x" * 80}</p>')
    assert "News" in (await fetcher.get("https://news.test/")).text
