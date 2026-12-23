"""Service icon discovery: the service's own favicon, read from the server behind the proxy.

For sites checked through the proxy the "backend" is the site's own address.
No logo sets and no internet access: the app requests the backend's "/" page, looks for
<link rel="icon"> and, failing that, /favicon.ico. Only the destination is contacted: apps
often redirect to their public address (e.g. /login on the public domain) or put the public
address in their links, so from any URL/redirect only the path is kept, requested from the
backend again. Responses are size-limited and accepted only if they look like an image
(checked on content, not on Content-Type).
Internal backends often use self-signed certificates, so TLS is not verified here.
"""
import http.client
import ssl
import time
import urllib.error
import urllib.request
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

from .probe import split_target

MAX_PAGE = 200_000
MAX_ICON = 256_000
MAX_LINKS = 4        # declared icons tried per page
TOTAL_TIMEOUTS = 4   # one search takes at most this many request timeouts


class _IconLinks(HTMLParser):
    """Collect (priority, href) from <link rel="icon"|"shortcut icon"|"apple-touch-icon">."""

    def __init__(self):
        super().__init__()
        self.found = []

    def handle_starttag(self, tag, attrs):
        if tag != "link":
            return
        a = dict(attrs)
        rel = (a.get("rel") or "").lower().split()
        href = a.get("href")
        if href and "icon" in rel:
            self.found.append((0, href))
        elif href and "apple-touch-icon" in rel:
            self.found.append((1, href))


def icon_links(html):
    parser = _IconLinks()
    try:
        parser.feed(html)
    except Exception:  # broken HTML: use whatever was found so far
        pass
    return [href for _, href in sorted(parser.found, key=lambda x: x[0])]


def sniff(data):
    """Image type from its content, or None if it is not an accepted image."""
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data.startswith(b"\x00\x00\x01\x00"):
        return "image/x-icon"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if b"<svg" in data[:1024].lower():
        return "image/svg+xml"
    return None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # redirects are followed manually, to stay on the destination


def _default_opener():
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx), _NoRedirect)


class IconFetcher:
    def __init__(self, timeout, opener=None, clock=time.monotonic):
        self._timeout = timeout
        self._clock = clock
        self._opener = opener or _default_opener()

    @staticmethod
    def _on_backend(base, url):
        """Keep only the path (and query) of `url`, requested from the backend; None for unsupported schemes."""
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return None
        # Appended, not resolved: urljoin would read a path that starts with // as another server.
        return base.rstrip("/") + "/" + parsed.path.lstrip("/") + (f"?{parsed.query}" if parsed.query else "")

    def _left(self, deadline):
        left = deadline - self._clock()
        if left <= 0:
            raise TimeoutError("the icon search took too long")
        return left

    def _read(self, resp, limit, deadline):
        """Read in pieces: the socket timeout alone does not stop a backend that sends a byte at a time."""
        data = b""
        while len(data) <= limit:
            piece = resp.read1(limit + 1 - len(data))
            if not piece:
                break
            data += piece
            self._left(deadline)
        return data

    def _get(self, base, url, limit, deadline):
        """GET with manually followed redirects (max 5), all mapped onto the backend. -> (bytes, final_url) | None."""
        for _ in range(5):
            req = urllib.request.Request(url, headers={"User-Agent": "proxyroutes-icon"})
            try:
                with self._opener.open(req, timeout=min(self._timeout, self._left(deadline))) as resp:
                    data = self._read(resp, limit, deadline)
            except urllib.error.HTTPError as exc:
                location = exc.headers.get("Location") if exc.code in (301, 302, 303, 307, 308) else None
                nxt = self._on_backend(base, urljoin(url, location)) if location else None
                if nxt is None:
                    raise
                url = nxt
                continue
            return None if len(data) > limit else (data, url)
        return None

    @staticmethod
    def _start_pages(target):
        if "://" in target:
            return [target]
        host, port = split_target(target)
        schemes = ("https", "http") if port in (443, 8443, 9443) else ("http", "https")
        return [f"{scheme}://{f'[{host}]' if ':' in host else host}:{port}/" for scheme in schemes]

    def fetch(self, target):
        """"ip:port" or the URL of a site -> (content_type, bytes) or None."""
        try:
            pages = self._start_pages(target)
        except ValueError:
            return None
        deadline = self._clock() + TOTAL_TIMEOUTS * self._timeout
        for start in pages:
            base = urljoin(start, "/")
            candidates = []
            try:
                page = self._get(base, start, MAX_PAGE, deadline)
                if page:
                    html = page[0].decode("utf-8", "replace")
                    candidates = [self._on_backend(base, urljoin(page[1], h)) for h in icon_links(html)[:MAX_LINKS]]
            except urllib.error.HTTPError:
                pass   # the backend answers, but "/" does not: still try /favicon.ico
            except (OSError, ValueError, http.client.HTTPException):
                continue   # wrong scheme or closed port: try the other one
            candidates.append(urljoin(base, "/favicon.ico"))
            for url in candidates:
                if url is None:
                    continue
                try:
                    got = self._get(base, url, MAX_ICON, deadline)
                except (OSError, ValueError, http.client.HTTPException):
                    continue
                kind = sniff(got[0]) if got else None
                if kind:
                    return kind, got[0]
            # no icon on this scheme (e.g. plain HTTP to an HTTPS port errors out): try the other one too
        return None
