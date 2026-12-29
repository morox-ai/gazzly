from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from gazzly.exceptions import ParseError

TRACKING = {"fbclid", "gclid", "yclid", "igshid", "mc_cid", "mc_eid", "cmpid"}
TRACKING_PREFIXES = ("utm_", "at_")
DEFAULT_PORTS = {"http": 80, "https": 443}
MAX_URL_BYTES = 2000


def is_web_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
        usable = parts.scheme in DEFAULT_PORTS and bool(parts.hostname) and parts.port != 0
        return usable and len(canonicalize(url).encode()) <= MAX_URL_BYTES
    except ValueError:
        return False


def resolve_link(base: str, link: str) -> str | None:
    try:
        url = urljoin(base, link.strip())
    except ValueError:
        return None
    return urlsplit(url).geturl() if is_web_url(url) else None


def has_scheme(address: str) -> bool:
    return "://" in address


def normalize_address(address: str, default_scheme: str = "https") -> str:
    address = address.strip()
    url = address if has_scheme(address) else f"{default_scheme}://{address}"
    if not address.isprintable() or not is_web_url(url) or "." not in site_of(url):
        raise ParseError(f"{address!r} is not a web address")
    return urlsplit(url).geturl()


def site_of(url: str) -> str:
    return (urlsplit(url).hostname or "").removeprefix("www.")


def canonicalize(url: str) -> str:
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.port and parts.port != DEFAULT_PORTS.get(parts.scheme):
        host = f"{host}:{parts.port}"
    route = parts.fragment if parts.fragment.startswith(("/", "!")) else ""
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key.lower() not in TRACKING and not key.lower().startswith(TRACKING_PREFIXES)
    ]
    return urlunsplit((parts.scheme.lower(), host, parts.path.rstrip("/"), urlencode(sorted(query)), route))


def source_key(url: str) -> str:
    return canonicalize(url).split("://", 1)[1].removeprefix("www.")
