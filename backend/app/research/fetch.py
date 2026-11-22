"""Safe page fetcher for the research agent's fetch_page tool (RESEARCH_SPEC.md section 8.3).

The agent chooses the URLs, so every fetch is treated as untrusted:
1. Only http and https on the default ports, with no credentials in the URL.
2. The host is resolved once and every address must be public. The request then connects to that
   checked address (Host header and TLS SNI keep the real name), so DNS cannot change between the
   check and the connection.
3. Redirects are followed by hand, at most 5, and each hop is checked again.
4. Downloads stop at a size cap. Only HTML, PDF and plain text are accepted.
"""

import asyncio
import io
import ipaddress
import logging
import re
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

from app.research.search import domain_of

logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logging.getLogger("trafilatura").setLevel(logging.ERROR)
logging.getLogger("pypdf").setLevel(logging.ERROR)

TIMEOUT_SECONDS = 10.0
DNS_TIMEOUT_SECONDS = 5.0
MAX_REDIRECTS = 5
MAX_BYTES = 5 * 1024 * 1024
MODEL_TEXT_CHARS = 40_000
FIND_LEAD_CHARS = 500
MAX_FIND_MATCHES = 20
ALLOWED_PORTS = {None, 80, 443}
USER_AGENT = "KnowYourVoteCO-research/0.1 (student project; read-only)"

BLOCKED_URL = "BLOCKED_URL"
FETCH_ERROR = "FETCH_ERROR"
UNSUPPORTED_TYPE = "UNSUPPORTED_TYPE"
TOO_LARGE = "TOO_LARGE"

HTML_TYPES = {"text/html", "application/xhtml+xml"}
PDF_TYPES = {"application/pdf"}
TEXT_TYPES = {"text/plain"}

Resolver = Callable[[str], Awaitable[list[str]]]


class FetchError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class FetchedPage:
    url: str
    final_url: str
    domain: str
    content_type: str
    title: str
    outlet: str
    published_at: str | None
    text: str
    retrieved_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def for_model(self, start: int = 0, limit: int = MODEL_TEXT_CHARS) -> dict:
        """One window of the text for the agent. Long documents (the Blue Book is about 320,000 characters)
        are read in windows: call again with start = next_start. The full text stays on the page object."""
        total = len(self.text)
        start = max(0, min(start, total))
        end = min(total, start + limit)
        return {
            "url": self.url,
            "final_url": self.final_url,
            "domain": self.domain,
            "title": self.title,
            "outlet": self.outlet,
            "published_at": self.published_at,
            "text": self.text[start:end],
            "start": start,
            "next_start": end if end < total else None,
            "total_chars": total,
        }

    def find(self, phrase: str, after: int = 0, lead: int = FIND_LEAD_CHARS) -> dict:
        """Where a phrase occurs, so the agent can jump to a section instead of reading every window.
        Case-insensitive. Returns every match position (up to 20) and a suggested window start for the
        first match at or after `after`, backed up by `lead` characters for context."""
        phrase = " ".join(phrase.split()).lower()
        if not phrase:
            return {"phrase": phrase, "matches": [], "next_match_start": None}
        haystack = self.text.lower()
        matches, position = [], haystack.find(phrase)
        while position != -1 and len(matches) < MAX_FIND_MATCHES:
            matches.append(position)
            position = haystack.find(phrase, position + 1)
        following = next((m for m in matches if m >= after), None)
        return {
            "phrase": phrase,
            "matches": matches,
            "next_match_start": None if following is None else max(0, following - lead),
        }


async def system_resolver(host: str) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await asyncio.wait_for(
        loop.getaddrinfo(host, None, type=socket.SOCK_STREAM), timeout=DNS_TIMEOUT_SECONDS
    )
    return sorted({info[4][0] for info in infos})


def is_public_ip(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        # Python 3.13 already marks IPv4-mapped and 6to4 ranges as non-global. Python 3.12 (still allowed
        # by pyproject) does not cover 6to4, so check the embedded IPv4 address explicitly.
        embedded = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        if embedded is not None and not is_public_ip(str(embedded)):
            return False
    return ip.is_global and not ip.is_multicast


def check_url(url: str) -> tuple[str, str, int | None]:
    """Return (scheme, host, port) or raise BLOCKED_URL."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as error:
        raise FetchError(BLOCKED_URL, "malformed URL") from error
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower().rstrip(".")
    if scheme not in ("http", "https"):
        raise FetchError(BLOCKED_URL, "scheme")
    if not host:
        raise FetchError(BLOCKED_URL, "no host")
    if parts.username or parts.password:
        raise FetchError(BLOCKED_URL, "credentials in URL")
    if port not in ALLOWED_PORTS:
        raise FetchError(BLOCKED_URL, "port")
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise FetchError(BLOCKED_URL, "local host name")
    return scheme, host, port


def _pinned_url(url: str, ip: str) -> str:
    parts = urlsplit(url)
    host = f"[{ip}]" if ":" in ip else ip
    netloc = f"{host}:{parts.port}" if parts.port else host
    return urlunsplit((parts.scheme, netloc, parts.path or "/", parts.query, ""))


def _media_type(header: str | None, body_start: bytes) -> str:
    media = (header or "").split(";", 1)[0].strip().lower()
    if body_start.startswith(b"%PDF-"):
        return "application/pdf"
    if not media or media == "application/octet-stream":
        sniff = body_start[:512].lstrip().lower()
        if sniff.startswith((b"<!doctype html", b"<html")):
            return "text/html"
    return media


class SafeFetcher:
    def __init__(
        self,
        resolver: Resolver = system_resolver,
        transport: httpx.AsyncBaseTransport | None = None,
        max_bytes: int = MAX_BYTES,
        timeout: float = TIMEOUT_SECONDS,
    ):
        self._resolve = resolver
        self._transport = transport
        self._max_bytes = max_bytes
        self._timeout = timeout

    async def fetch(self, url: str) -> FetchedPage:
        try:
            return await asyncio.wait_for(self._fetch(url), timeout=self._timeout * (MAX_REDIRECTS + 1))
        except TimeoutError as error:
            raise FetchError(FETCH_ERROR, "timeout") from error

    def _client(self) -> httpx.AsyncClient:
        # The connection must go to the checked address, so proxies are never used. An explicit transport
        # turns off httpx's environment proxy mounts, and trust_env=False also ignores .netrc and SSL_CERT_*.
        return httpx.AsyncClient(
            transport=self._transport or httpx.AsyncHTTPTransport(),
            timeout=self._timeout,
            follow_redirects=False,
            trust_env=False,
        )

    async def _fetch(self, url: str) -> FetchedPage:
        current = url.strip()
        async with self._client() as client:
            for _ in range(MAX_REDIRECTS + 1):
                scheme, host, _port = check_url(current)
                ip = await self._checked_address(host)
                request = client.build_request(
                    "GET",
                    _pinned_url(current, ip),
                    headers={
                        "Host": urlsplit(current).netloc.rsplit("@", 1)[-1],
                        "User-Agent": USER_AGENT,
                        "Accept": "text/html,application/xhtml+xml,application/pdf,text/plain;q=0.9",
                    },
                    extensions={"sni_hostname": host} if scheme == "https" else {},
                )
                try:
                    response = await client.send(request, stream=True)
                except httpx.HTTPError as error:
                    raise FetchError(FETCH_ERROR, type(error).__name__) from error
                try:
                    if response.status_code in (301, 302, 303, 307, 308):
                        location = response.headers.get("location")
                        if not location:
                            raise FetchError(FETCH_ERROR, "redirect without location")
                        current = urljoin(current, location)
                        continue
                    if response.status_code >= 400:
                        raise FetchError(FETCH_ERROR, f"HTTP {response.status_code}")
                    body = await self._read_capped(response)
                    media = _media_type(response.headers.get("content-type"), body[:1024])
                finally:
                    await response.aclose()
                return extract_page(url, current, media, body, response.charset_encoding)
        raise FetchError(FETCH_ERROR, "too many redirects")

    async def _checked_address(self, host: str) -> str:
        if _is_ip_literal(host):
            addresses = [host]
        else:
            try:
                addresses = await self._resolve(host)
            except (OSError, TimeoutError) as error:
                raise FetchError(FETCH_ERROR, "DNS lookup failed") from error
        if not addresses:
            raise FetchError(FETCH_ERROR, "DNS lookup failed")
        if not all(is_public_ip(address) for address in addresses):
            raise FetchError(BLOCKED_URL, "non-public address")
        return addresses[0]

    async def _read_capped(self, response: httpx.Response) -> bytes:
        declared = response.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > self._max_bytes:
            raise FetchError(TOO_LARGE, f"{declared} bytes")
        chunks, total = [], 0
        try:
            async for chunk in response.aiter_bytes():
                total += len(chunk)
                if total > self._max_bytes:
                    raise FetchError(TOO_LARGE, f"over {self._max_bytes} bytes")
                chunks.append(chunk)
        except httpx.HTTPError as error:
            raise FetchError(FETCH_ERROR, type(error).__name__) from error
        return b"".join(chunks)


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return False


# ---------------------------------------------------------------- text extraction

_SPACES = re.compile(r"[ \t\f\v ]+")
_BLANK_LINES = re.compile(r"\n\s*\n+")


def normalize_text(text: str) -> str:
    lines = [_SPACES.sub(" ", line).strip() for line in text.replace("\r", "\n").split("\n")]
    return _BLANK_LINES.sub("\n\n", "\n".join(lines)).strip()


INTERSTITIAL_MAX_CHARS = 600
_INTERSTITIAL = re.compile(
    r"javascript (is )?(disabled|required)|enable javascript|checking your browser|verify you are (a )?human"
    r"|just a moment\.\.\.|access denied|attention required|are you a robot",
    re.IGNORECASE,
)


def looks_like_interstitial(title: str, text: str) -> bool:
    """A short page whose title or text is a JavaScript wall or bot check, not the article.
    Ballotpedia returned one of these in the 2026-11-12 live check."""
    return len(text) <= INTERSTITIAL_MAX_CHARS and bool(_INTERSTITIAL.search(f"{title}\n{text}"))


def extract_page(url: str, final_url: str, media: str, body: bytes, encoding: str | None) -> FetchedPage:
    if media in HTML_TYPES:
        title, outlet, published, text = _extract_html(body, final_url, encoding)
    elif media in PDF_TYPES:
        title, outlet, published, text = _extract_pdf(body)
    elif media in TEXT_TYPES:
        title, outlet, published = "", "", None
        text = body.decode(encoding or "utf-8", errors="replace")
    else:
        raise FetchError(UNSUPPORTED_TYPE, media or "unknown")
    text = normalize_text(text)
    if not text:
        raise FetchError(FETCH_ERROR, "no readable text")
    if media in HTML_TYPES and looks_like_interstitial(title, text):
        raise FetchError(FETCH_ERROR, "site returned a JavaScript or bot check page")
    domain = domain_of(final_url)
    return FetchedPage(
        url=url,
        final_url=final_url,
        domain=domain,
        content_type=media,
        title=title or domain,
        outlet=outlet or domain,
        published_at=published,
        text=text,
    )


def _extract_html(body: bytes, url: str, encoding: str | None) -> tuple[str, str, str | None, str]:
    import trafilatura

    html = body.decode(encoding or "utf-8", errors="replace")
    text = trafilatura.extract(
        html, url=url, include_comments=False, include_tables=True, favor_recall=True, deduplicate=True
    )
    if not text:
        text = trafilatura.html2txt(html) or ""
    metadata = trafilatura.extract_metadata(html, default_url=url)
    title = (metadata.title or "") if metadata else ""
    outlet = (metadata.sitename or "") if metadata else ""
    published = (metadata.date or None) if metadata else None
    return title.strip(), outlet.strip(), published, text


def _extract_pdf(body: bytes) -> tuple[str, str, str | None, str]:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(body))
        pages = [page.extract_text() or "" for page in reader.pages]
        info = reader.metadata
    except (PdfReadError, ValueError, KeyError, TypeError) as error:
        raise FetchError(FETCH_ERROR, "unreadable PDF") from error
    title = str(info.title) if info and info.title else ""
    return title.strip(), "", None, "\n\n".join(pages)
