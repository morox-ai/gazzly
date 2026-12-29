import asyncio
import ipaddress
import re
import socket
from collections import defaultdict
from collections.abc import AsyncGenerator, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpcore
import httpx
from httpcore._backends.anyio import AnyIOBackend

from gazzly.exceptions import FetchError
from gazzly.ingest.urls import is_web_url, site_of

MAX_BYTES = 10 * 1024 * 1024
MAX_REDIRECTS = 5
TOTAL_TIMEOUT = 30
REQUESTS_PER_SITE = 3
DECLARED_CHARSET = re.compile(rb"""charset=["']?([\w-]+)""", re.IGNORECASE)
TEMPORARY_STATUSES = {408, 425, 429, 500, 502, 503, 504}
GLOBAL_UNICAST = ipaddress.IPv6Network("2000::/3")
TRANSLATED_NETWORKS = [
    ipaddress.IPv6Network("64:ff9b::/96"),
    ipaddress.IPv6Network("::ffff:0:0:0/96"),
    ipaddress.IPv6Network("::/96"),
]
ALLOWED_PORTS = {80, 443}
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; NewsReader/1.0)",
    "Accept": "text/html,application/rss+xml,application/atom+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en,ru;q=0.9",
}


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv4Address):
        return ip.is_global and not ip.is_multicast
    if ip.ipv4_mapped or any(ip in network for network in TRANSLATED_NETWORKS):
        return is_public(str(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)))
    if ip.sixtofour:
        return is_public(str(ip.sixtofour))
    return ip.is_global and ip in GLOBAL_UNICAST


class PublicNetworkBackend(httpcore.AsyncNetworkBackend):
    def __init__(self) -> None:
        self._backend: httpcore.AsyncNetworkBackend = AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        if port not in ALLOWED_PORTS:
            raise httpcore.ConnectError(f"port {port} is not allowed")
        try:
            records = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except (OSError, UnicodeError) as err:
            raise httpcore.ConnectError(f"cannot resolve {host}") from err
        addresses = list(dict.fromkeys(str(record[4][0]) for record in records))
        if not addresses or not all(is_public(address) for address in addresses):
            raise httpcore.ConnectError(f"{host} is not a public address")
        failure: Exception | None = None
        for address in addresses:
            try:
                return await self._backend.connect_tcp(address, port, timeout, local_address, socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as err:
                failure = err
        raise httpcore.ConnectError(f"cannot connect to {host}") from failure

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        raise httpcore.ConnectError("unix sockets are not allowed")

    async def sleep(self, seconds: float) -> None:
        await self._backend.sleep(seconds)


class PublicTransport(httpx.AsyncHTTPTransport):
    def __init__(self) -> None:
        super().__init__(trust_env=False)
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=httpx.create_ssl_context(trust_env=False),
            max_connections=50,
            max_keepalive_connections=10,
            network_backend=PublicNetworkBackend(),
        )


@dataclass(frozen=True, slots=True)
class Page:
    url: str
    content: bytes
    encoding: str | None = None
    etag: str | None = None
    last_modified: str | None = None

    @property
    def text(self) -> str:
        declared = DECLARED_CHARSET.search(self.content[:4096])
        encoding = self.encoding or (declared[1].decode("ascii") if declared else "utf-8")
        try:
            return self.content.decode(encoding, errors="replace")
        except (LookupError, UnicodeError):
            return self.content.decode("utf-8", errors="replace")


class Fetcher:
    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http
        self._sites: defaultdict[str, asyncio.Semaphore] = defaultdict(
            lambda: asyncio.Semaphore(REQUESTS_PER_SITE)
        )

    async def get(self, url: str) -> Page:
        page = await self.get_if_changed(url, None, None)
        if page is None:
            raise FetchError(f"{url} answered 304 to an unconditional request")
        return page

    async def get_if_changed(self, url: str, etag: str | None, last_modified: str | None) -> Page | None:
        if not is_web_url(url):
            raise FetchError("only http and https addresses are supported")
        conditions = {"If-None-Match": etag, "If-Modified-Since": last_modified}
        headers = {name: value for name, value in conditions.items() if value}
        try:
            async with self._sites[site_of(url)], asyncio.timeout(TOTAL_TIMEOUT):
                async with self._http.stream("GET", url, headers=headers) as response:
                    if response.status_code == httpx.codes.NOT_MODIFIED:
                        return None
                    if not response.is_success:
                        raise FetchError(
                            f"{url} answered {response.status_code}",
                            temporary=response.status_code in TEMPORARY_STATUSES,
                        )
                    return Page(
                        url=str(response.url),
                        content=await self._read(response),
                        encoding=response.charset_encoding,
                        etag=response.headers.get("etag"),
                        last_modified=response.headers.get("last-modified"),
                    )
        except (httpx.HTTPError, httpx.InvalidURL, TimeoutError, ValueError, LookupError) as err:
            raise FetchError(
                f"{url} could not be fetched: {err or type(err).__name__}",
                temporary=isinstance(err, httpx.TransportError | TimeoutError),
            ) from err

    async def _read(self, response: httpx.Response) -> bytes:
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body += chunk
            if len(body) > MAX_BYTES:
                raise FetchError(f"{response.url} is larger than {MAX_BYTES} bytes")
        return bytes(body)


@asynccontextmanager
async def open_fetcher(transport: httpx.AsyncBaseTransport | None = None) -> AsyncGenerator[Fetcher]:
    async with httpx.AsyncClient(
        transport=transport or PublicTransport(),
        headers=HEADERS,
        follow_redirects=True,
        max_redirects=MAX_REDIRECTS,
        timeout=15,
        trust_env=False,
    ) as http:
        yield Fetcher(http)
