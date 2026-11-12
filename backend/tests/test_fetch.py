import httpx
import pytest

from app.research.fetch import (
    BLOCKED_URL,
    FETCH_ERROR,
    MAX_REDIRECTS,
    TOO_LARGE,
    UNSUPPORTED_TYPE,
    FetchedPage,
    FetchError,
    SafeFetcher,
    check_url,
    is_public_ip,
    normalize_text,
)

PUBLIC_IP = "93.184.216.34"

ARTICLE_HTML = b"""<!doctype html><html><head>
<title>Amendment 81 explained | Example News</title>
<meta property="og:site_name" content="Example News">
<script>window.secret = "do not extract this script";</script>
</head><body>
<nav>Home | Politics | Sports</nav>
<article>
<h1>Amendment 81 explained</h1>
<p>Amendment 81 would require law enforcement to notify the U.S. Department of Homeland Security after charging certain individuals.</p>
<p>Supporters say the measure improves coordination between local police and federal agencies in serious criminal cases.</p>
<p>Opponents say the measure would discourage immigrant communities from reporting crimes and cooperating with police.</p>
</article>
<footer>Copyright Example News</footer>
</body></html>"""


def make_pdf(text: str) -> bytes:
    content = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Title (2026 Blue Book) >>",
    ]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R /Info 6 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)


def resolver_for(table: dict[str, list[str]]):
    async def resolve(host):
        if host not in table:
            raise OSError("no such host")
        return table[host]

    return resolve


def fetcher(handler, table=None, **kwargs):
    table = table if table is not None else {"example.com": [PUBLIC_IP]}
    return SafeFetcher(resolver=resolver_for(table), transport=httpx.MockTransport(handler), **kwargs)


def html_response(request, body=ARTICLE_HTML):
    return httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"}, content=body)


async def expect_error(coro, code):
    with pytest.raises(FetchError) as error:
        await coro
    assert error.value.code == code
    return error.value


# ---------------------------------------------------------------- URL and address checks


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com/file",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "https://user:pass@example.com/",
        "https://example.com:8080/",
        "http://localhost/",
        "http://printer.local/",
        "http://metadata.google.internal/",
        "https:///nohost",
        "http://[::1",
    ],
)
def test_check_url_blocks(url):
    with pytest.raises(FetchError) as error:
        check_url(url)
    assert error.value.code == BLOCKED_URL


def test_check_url_allows_normal_urls():
    assert check_url("https://leg.colorado.gov/bluebook") == ("https", "leg.colorado.gov", None)
    assert check_url("http://Example.com:80/a")[1:] == ("example.com", 80)


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.1.1", "169.254.169.254", "0.0.0.0",
        "100.64.0.1", "224.0.0.1", "255.255.255.255", "::1", "::", "fe80::1", "fc00::1",
        "::ffff:127.0.0.1", "::ffff:10.0.0.1", "2002:7f00:1::", "not-an-ip",
    ],
)
def test_non_public_addresses(address):
    assert not is_public_ip(address)


@pytest.mark.parametrize("address", ["8.8.8.8", PUBLIC_IP, "2606:4700:4700::1111"])
def test_public_addresses(address):
    assert is_public_ip(address)


async def test_host_resolving_to_private_address_is_blocked():
    handler_called = []
    f = fetcher(lambda r: handler_called.append(r) or html_response(r), {"evil.example": ["10.0.0.5"]})
    await expect_error(f.fetch("https://evil.example/"), BLOCKED_URL)
    assert handler_called == []


async def test_any_private_address_among_several_blocks():
    f = fetcher(html_response, {"mixed.example": [PUBLIC_IP, "127.0.0.1"]})
    await expect_error(f.fetch("https://mixed.example/"), BLOCKED_URL)


async def test_private_ip_literal_is_blocked_without_dns():
    f = fetcher(html_response, {})
    await expect_error(f.fetch("http://169.254.169.254/latest/meta-data/"), BLOCKED_URL)
    await expect_error(f.fetch("http://[::1]/"), BLOCKED_URL)


async def test_dns_failure_is_fetch_error():
    await expect_error(fetcher(html_response, {}).fetch("https://nowhere.example/"), FETCH_ERROR)


# ---------------------------------------------------------------- connection pinning


async def test_request_connects_to_checked_ip_with_original_host_and_sni():
    seen = {}

    def handler(request: httpx.Request):
        seen["url_host"] = request.url.host
        seen["host_header"] = request.headers["host"]
        seen["sni"] = request.extensions.get("sni_hostname")
        seen["path"] = request.url.raw_path
        return html_response(request)

    page = await fetcher(handler).fetch("https://example.com/news/a81?x=1#frag")
    assert seen == {"url_host": PUBLIC_IP, "host_header": "example.com", "sni": "example.com", "path": b"/news/a81?x=1"}
    assert page.final_url == "https://example.com/news/a81?x=1#frag"


async def test_plain_http_sends_no_sni():
    seen = {}

    def handler(request):
        seen["sni"] = request.extensions.get("sni_hostname")
        return html_response(request)

    await fetcher(handler).fetch("http://example.com/")
    assert seen["sni"] is None


@pytest.mark.parametrize("variable", ["HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy"])
async def test_default_client_ignores_proxy_environment(monkeypatch, variable):
    # Tests inject a MockTransport, which already disables httpx's proxy mounts, so check the real default client.
    monkeypatch.setenv(variable, "http://10.0.0.1:3128")
    async with SafeFetcher()._client() as client:
        assert client._mounts == {}
        assert isinstance(client._transport, httpx.AsyncHTTPTransport)


# ---------------------------------------------------------------- redirects


async def test_relative_redirect_is_followed_and_final_url_recorded():
    def handler(request):
        if request.url.path == "/old":
            return httpx.Response(301, headers={"location": "/new"})
        return html_response(request)

    page = await fetcher(handler).fetch("https://example.com/old")
    assert page.url == "https://example.com/old"
    assert page.final_url == "https://example.com/new"


async def test_redirect_to_private_host_is_blocked():
    table = {"example.com": [PUBLIC_IP], "internal.example": ["192.168.0.10"]}

    def handler(request):
        return httpx.Response(302, headers={"location": "http://internal.example/admin"})

    await expect_error(fetcher(handler, table).fetch("https://example.com/"), BLOCKED_URL)


async def test_redirect_to_blocked_scheme_is_blocked():
    def handler(request):
        return httpx.Response(302, headers={"location": "file:///etc/passwd"})

    await expect_error(fetcher(handler).fetch("https://example.com/"), BLOCKED_URL)


async def test_too_many_redirects():
    hops = []

    def handler(request):
        hops.append(request.url.path)
        return httpx.Response(302, headers={"location": f"/hop{len(hops)}"})

    error = await expect_error(fetcher(handler).fetch("https://example.com/"), FETCH_ERROR)
    assert "redirects" in error.detail
    assert len(hops) == MAX_REDIRECTS + 1


async def test_redirect_without_location():
    await expect_error(fetcher(lambda r: httpx.Response(302)).fetch("https://example.com/"), FETCH_ERROR)


# ---------------------------------------------------------------- size, type and status


async def test_declared_size_over_cap_is_too_large():
    def handler(request):
        return httpx.Response(200, headers={"content-type": "text/html"}, content=b"x" * 2000)

    await expect_error(fetcher(handler, max_bytes=1000).fetch("https://example.com/"), TOO_LARGE)


async def test_streamed_size_over_cap_is_too_large():
    async def chunks():
        for _ in range(10):
            yield b"<p>" + b"x" * 200 + b"</p>"

    def handler(request):
        return httpx.Response(200, headers={"content-type": "text/html"}, content=chunks())

    await expect_error(fetcher(handler, max_bytes=1000).fetch("https://example.com/"), TOO_LARGE)


@pytest.mark.parametrize("content_type", ["image/png", "application/zip", "application/json", "video/mp4"])
async def test_unsupported_types(content_type):
    def handler(request):
        return httpx.Response(200, headers={"content-type": content_type}, content=b"\x89PNG data")

    await expect_error(fetcher(handler).fetch("https://example.com/f"), UNSUPPORTED_TYPE)


@pytest.mark.parametrize("status", [403, 404, 500, 503])
async def test_http_errors(status):
    await expect_error(fetcher(lambda r: httpx.Response(status)).fetch("https://example.com/"), FETCH_ERROR)


async def test_connection_error_and_timeout():
    def refuse(request):
        raise httpx.ConnectError("refused")

    def slow(request):
        raise httpx.ReadTimeout("slow")

    await expect_error(fetcher(refuse).fetch("https://example.com/"), FETCH_ERROR)
    await expect_error(fetcher(slow).fetch("https://example.com/"), FETCH_ERROR)


# ---------------------------------------------------------------- extraction


async def test_html_extraction_keeps_article_and_drops_scripts():
    page = await fetcher(html_response).fetch("https://example.com/a81")
    assert isinstance(page, FetchedPage)
    assert page.content_type == "text/html"
    assert "Amendment 81 explained" in page.title
    assert "notify the U.S. Department of Homeland Security" in page.text
    assert "Opponents say the measure" in page.text
    assert "window.secret" not in page.text
    assert page.domain == "example.com"


async def test_pdf_extraction_by_content_type():
    pdf = make_pdf("Amendment 87 establishes a graduated income tax.")

    def handler(request):
        return httpx.Response(200, headers={"content-type": "application/pdf"}, content=pdf)

    page = await fetcher(handler).fetch("https://example.com/bluebook.pdf")
    assert page.content_type == "application/pdf"
    assert page.title == "2026 Blue Book"
    assert "graduated income tax" in page.text


async def test_pdf_detected_by_magic_bytes_when_type_is_wrong():
    pdf = make_pdf("Proposition NN raises the TABOR revenue cap.")

    def handler(request):
        return httpx.Response(200, headers={"content-type": "application/octet-stream"}, content=pdf)

    page = await fetcher(handler).fetch("https://example.com/download")
    assert "TABOR revenue cap" in page.text


async def test_broken_pdf_is_fetch_error():
    def handler(request):
        return httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF-1.4 garbage")

    await expect_error(fetcher(handler).fetch("https://example.com/x.pdf"), FETCH_ERROR)


async def test_plain_text_is_accepted():
    def handler(request):
        return httpx.Response(200, headers={"content-type": "text/plain"}, content=b"Line one.\n\n\n\nLine   two.")

    page = await fetcher(handler).fetch("https://example.com/t.txt")
    assert page.text == "Line one.\n\nLine two."


async def test_empty_page_is_fetch_error():
    def handler(request):
        return httpx.Response(200, headers={"content-type": "text/html"}, content=b"<html><body></body></html>")

    await expect_error(fetcher(handler).fetch("https://example.com/"), FETCH_ERROR)


def test_normalize_text_collapses_spaces_and_blank_lines():
    assert normalize_text("  a \t b c \r\n\n\n\n d  ") == "a b c\n\nd"


def make_page(text):
    return FetchedPage(
        url="u", final_url="u", domain="d", content_type="text/plain", title="t", outlet="o",
        published_at=None, text=text,
    )


def test_for_model_reads_long_text_in_windows():
    page = make_page("".join(str(i % 10) for i in range(25)))
    first = page.for_model(limit=10)
    assert first["text"] == "0123456789"
    assert (first["start"], first["next_start"], first["total_chars"]) == (0, 10, 25)
    third = page.for_model(start=20, limit=10)
    assert third["text"] == "01234"
    assert third["next_start"] is None
    assert len(page.text) == 25


def test_for_model_clamps_out_of_range_start():
    page = make_page("abcdef")
    assert page.for_model(start=-5, limit=3)["text"] == "abc"
    past_end = page.for_model(start=99, limit=3)
    assert past_end["text"] == "" and past_end["next_start"] is None


INTERSTITIAL_PAGES = [
    b"<html><head><title>JavaScript is disabled</title></head><body><p>JavaScript is disabled. Please enable JavaScript to view this page.</p></body></html>",
    b"<html><head><title>Just a moment...</title></head><body><p>Checking your browser before accessing the site.</p></body></html>",
    b"<html><head><title>Attention Required!</title></head><body><p>Please verify you are a human to continue.</p></body></html>",
]


@pytest.mark.parametrize("body", INTERSTITIAL_PAGES)
async def test_bot_check_pages_are_fetch_errors(body):
    error = await expect_error(fetcher(lambda r: html_response(r, body)).fetch("https://example.com/"), FETCH_ERROR)
    assert "bot check" in error.detail


async def test_long_article_mentioning_javascript_is_not_an_interstitial():
    paragraphs = b"".join(
        b"<p>Paragraph %d about Amendment 81 and how election offices handle ballots and counting.</p>" % i
        for i in range(12)
    )
    body = b"<html><head><title>Voting guide</title></head><body><article>" \
        b"<p>Please enable JavaScript to use the interactive map. The rest of this guide works without it.</p>" + paragraphs + \
        b"</article></body></html>"
    page = await fetcher(lambda r: html_response(r, body)).fetch("https://example.com/")
    assert "Amendment 81" in page.text



def test_find_lists_matches_case_insensitively_and_suggests_a_window():
    toc = "Contents: Amendment 81, page 12. "
    section = "x" * 1000 + " AMENDMENT 81 full text. "
    text = toc + section + "y" * 1000 + " amendment 81 analysis"
    page = make_page(text)
    first, second, third = 10, text.index("AMENDMENT 81"), text.index("amendment 81 analysis")
    result = page.find("Amendment 81", lead=10)
    assert result["matches"] == [first, second, third]
    assert result["next_match_start"] == first - 10
    assert page.find("amendment 81", after=100, lead=10)["next_match_start"] == second - 10
    assert page.find("amendment 81", after=second + 1, lead=10)["next_match_start"] == third - 10


def test_find_collapses_spaces_in_phrase_and_handles_misses():
    page = make_page("Proposition NN raises the cap.")
    assert page.find("  proposition    nn ")["matches"] == [0]
    assert page.find("Amendment 99") == {"phrase": "amendment 99", "matches": [], "next_match_start": None}
    assert page.find("   ")["matches"] == []
    assert page.find("cap", after=1000)["next_match_start"] is None


def test_find_caps_number_of_matches():
    assert len(make_page("ab " * 100).find("ab")["matches"]) == 20


def test_find_lead_never_goes_negative():
    assert make_page("Amendment 87 text").find("amendment 87")["next_match_start"] == 0
