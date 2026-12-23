"""HTTP server: translates requests into Service calls."""
import ipaddress
import json
import logging
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from ..core.auth import SESSION_SECONDS, AuthError, TooManyTries
from ..core.layout import LayoutConflict, LayoutError

log = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).parent / "static"
STATIC_TYPES = {"index.html": "text/html; charset=utf-8",
                "app.js": "text/javascript; charset=utf-8",
                "edit.js": "text/javascript; charset=utf-8",
                "drag.js": "text/javascript; charset=utf-8",
                "tv.js": "text/javascript; charset=utf-8",
                "look.js": "text/javascript; charset=utf-8",
                "auth.js": "text/javascript; charset=utf-8",
                "settings.js": "text/javascript; charset=utf-8",
                "style.css": "text/css; charset=utf-8",
                "favicon.svg": "image/svg+xml"}
MAX_BODY = 512 * 1024
COOKIE = "proxyroutes_session"
OPEN_API = ("/api/login", "/api/session")    # answered without a session
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


class _UnsupportedType(Exception):
    pass


def _host_allowed(header, names):
    """Is the page open under one of our names? A site that resolves its own name to our address (DNS
    rebinding) counts as same-origin for the browser, but it cannot hide that name from the Host header.
    An IP address in Host is always fine: it involves no DNS."""
    if not header or "@" in header:
        return False
    try:
        host = (urlsplit("//" + header).hostname or "").removesuffix(".")
    except ValueError:
        return False
    if host in names:
        return True
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def make_handler(service, auth, poll_seconds, allowed_hosts, version):
    class Handler(BaseHTTPRequestHandler):
        server_version = "ProxyRoutes"

        def log_message(self, fmt, *args):
            log.info("%s %s", self.address_string(), fmt % args)

        def _send(self, status, body, ctype, extra=None):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in {**SECURITY_HEADERS, **(extra or {})}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, status=200, extra=None):
            self._send(status, json.dumps(obj, ensure_ascii=False).encode(), "application/json", extra)

        def _session(self):
            for part in (self.headers.get("Cookie") or "").split(";"):
                name, _, value = part.strip().partition("=")
                if name == COOKIE:
                    return value
            return None

        def _cookie(self, token):
            """Set the session cookie, or delete it (None)."""
            cookie = f"{COOKIE}={token or ''}; Path=/; HttpOnly; SameSite=Lax; Max-Age={SESSION_SECONDS if token else 0}"
            if (self.headers.get("X-Forwarded-Proto") or "").lower() == "https":
                cookie += "; Secure"
            return {"Set-Cookie": cookie}

        def _body(self):
            # Exact media type: a substring test let "text/plain; x=application/json" through,
            # and text/plain is a CORS "simple" request that browsers send cross-site.
            ctype = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
            if ctype != "application/json":
                raise _UnsupportedType()
            header = self.headers.get("Content-Length") or "0"
            if not re.fullmatch(r"[0-9]{1,9}", header):
                raise LayoutError("invalid Content-Length")
            length = int(header)
            if length > MAX_BODY:
                raise LayoutError("request too large")
            try:
                return json.loads(self.rfile.read(length) or b"null")
            except ValueError:
                raise LayoutError("invalid JSON")

        def _object(self):
            body = self._body()
            if not isinstance(body, dict):
                raise LayoutError("invalid request")
            return body

        def _guarded(self, handle):
            try:
                if not _host_allowed(self.headers.get("Host"), allowed_hosts):
                    return self._json({"error": "this name is not allowed: add it to ALLOWED_HOSTS, or open the page by its IP address"}, 421)
                path = self.path.partition("?")[0]
                if path.startswith("/api/") and path not in OPEN_API and not auth.allows(self._session()):
                    return self._json({"error": "log in first"}, 401)
                handle()
            except ConnectionError:
                raise                       # the client is gone: nobody to answer
            except Exception:
                log.exception("unexpected error in %s %s", self.command, self.path.partition("?")[0])
                self._json({"error": "internal error, see the container log"}, 500)

        def do_GET(self):
            self._guarded(self._get)

        def do_PUT(self):
            self._guarded(self._put)

        def _get(self):
            path, _, query = self.path.partition("?")
            if path == "/healthz":
                self._send(200, b"ok", "text/plain")
            elif path == "/api/state":
                state = service.state(force="refresh=1" in query)
                state["poll_seconds"] = poll_seconds
                state["password_set"] = auth.enabled()
                state["version"] = version
                self._json(state)
            elif path.startswith("/api/icon/"):
                icon = service.icon(unquote(path[len("/api/icon/"):]))
                if icon is None:
                    return self._json({"error": "no icon"}, 404)
                # image discovered on a backend: no scripts, short browser cache
                self._send(200, icon[1], icon[0], {
                    "Content-Security-Policy": "default-src 'none'; sandbox",
                    "Cache-Control": "private, max-age=3600"})
            elif path == "/api/health":
                self._json(service.health())
            elif path == "/api/settings":
                self._json({**service.get_settings(), "password_set": auth.enabled()})
            elif path == "/api/session":
                self._json({"password_set": auth.enabled(), "logged_in": auth.allows(self._session())})
            elif path in ("/", "/index.html"):
                self._static("index.html")
            elif path == "/favicon.ico":  # asked for by default, without reading the page
                self._static("favicon.svg")
            elif path.lstrip("/") in STATIC_TYPES:
                self._static(path.lstrip("/"))
            else:
                self._json({"error": "not found"}, 404)

        def _static(self, name):
            self._send(200, (STATIC_DIR / name).read_bytes(), STATIC_TYPES[name])

        def _same_origin(self):
            """Browsers always send Origin on PUT; a foreign one is a cross-site request."""
            origin = self.headers.get("Origin")
            if origin is None:
                return True
            return urlsplit(origin).netloc.lower() == (self.headers.get("Host") or "").lower()

        def _put(self):
            if not self._same_origin():
                return self._json({"error": "cross-origin request refused"}, 403)
            answer, extra = {"ok": True}, None
            try:
                if self.path == "/api/layout":
                    answer["rev"] = service.save_layout(self._body())
                elif self.path == "/api/settings":
                    service.save_settings(self._body())
                elif self.path == "/api/settings/test":
                    answer = service.check_settings(self._body())
                elif self.path == "/api/login":
                    extra = self._cookie(auth.login(self._object().get("password"), self.client_address[0]))
                elif self.path == "/api/logout":
                    auth.logout()
                    extra = self._cookie(None)
                elif self.path == "/api/password":
                    body = self._object()
                    extra = self._cookie(auth.change(body.get("current"), body.get("new")))
                else:
                    return self._json({"error": "not found"}, 404)
            except TooManyTries as exc:
                return self._json({"error": str(exc)}, 429)
            except AuthError as exc:
                return self._json({"error": str(exc)}, 403)
            except _UnsupportedType:
                return self._json({"error": "Content-Type must be application/json"}, 415)
            except LayoutError as exc:
                return self._json({"error": str(exc)}, 400)
            except LayoutConflict as exc:
                return self._json({"error": str(exc)}, 409)
            self._json(answer, extra=extra)

    return Handler


def create_server(addr, port, service, auth, poll_seconds, allowed_hosts, version):
    return ThreadingHTTPServer((addr, port), make_handler(service, auth, poll_seconds, allowed_hosts, version))
