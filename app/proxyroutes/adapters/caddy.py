"""Standalone Caddy, read through its admin API (GET only). The only place that knows its configuration format.

Only the `http` app is read: other parts of the configuration can hold secrets, such as DNS tokens.
"""
import re
import urllib.error

from ..core.service import SourceError
from .api_client import ApiClient
from .sites import NO_HOST, SiteList, is_exact

MAX_DEPTH = 20
NO_SERVER = "it only redirects or answers by itself"


def _dicts(value):
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _strings(value):
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _dict(value):
    return value if isinstance(value, dict) else {}


class CaddySource:
    def __init__(self, settings, timeout, opener=None):
        self._client = ApiClient(settings, timeout, opener)
        self.skipped = []    # (host, reason) of the last fetch

    def fetch(self):
        try:
            app, _ = self._client.get("/config/apps/http")
        except urllib.error.HTTPError as exc:
            raise SourceError(self._explain(exc.code))
        if app is not None and not isinstance(app, dict):
            raise SourceError("unexpected answer from Caddy (check the URL in Settings)")
        app, sites = app or {}, SiteList()
        # Other values for these two are ports inside a container or behind a router; the public ones stay 80 and 443.
        standard = {str(app.get("http_port") or 80): "80", str(app.get("https_port") or 443): "443"}
        for server in _dict(app.get("servers")).values():
            for listen in _strings(_dict(server).get("listen")):
                port = re.search(r"(?<!\d):(\d+)$", listen)
                if port and not listen.startswith(("udp", "unix", "fd")):
                    walk = _Walk(sites, server, standard.get(port.group(1), port.group(1)), listen)
                    walk.routes(server.get("routes"), None, None)
        self.skipped = sites.skipped()
        return sites.cards()

    @staticmethod
    def _explain(code):
        if code == 400:
            return "Caddy has no web sites in its configuration (HTTP 400)"
        if code == 401:
            return "Caddy refused the user and password (HTTP 401)"
        if code == 403:
            return "Caddy refused access (HTTP 403): see the README for how to open its admin API for reading"
        return f"no Caddy admin API at this address (HTTP {code})"


class _Walk:
    """Visits the nested routes of one server on one port."""

    def __init__(self, sites, server, port, listen):
        self._sites, self._port, self._listen = sites, port, listen
        auto = _dict(server.get("automatic_https"))
        self._tls = bool(server.get("tls_connection_policies"))
        self._auto = not auto.get("disable") and port != "80"
        self._plain = _strings(auto.get("skip"))

    def routes(self, routes, hosts, path, depth=0):
        """`hosts` and `path` come from the enclosing route; None = not limited."""
        for route in _dicts(routes) if depth < MAX_DEPTH else []:
            for matcher in _dicts(route.get("match")) or [{}]:
                inner_hosts = _strings(matcher.get("host")) if "host" in matcher else hosts
                inner_path = path
                if set(matcher) - {"host"}:       # limited by a path, or by something that gives no address
                    paths = _strings(matcher.get("path"))
                    inner_path = paths[0].rstrip("*") if paths else (path or "")
                for handler in _dicts(route.get("handle")):
                    self._handler(handler, inner_hosts, inner_path, depth)

    def _handler(self, handler, hosts, path, depth):
        kind = handler.get("handler")
        if kind == "subroute":
            self.routes(handler.get("routes"), hosts, path, depth + 1)
        elif kind == "reverse_proxy":
            dials = [str(u.get("dial") or "") for u in _dicts(handler.get("upstreams"))]
            self._found(hosts, path, next(filter(None, dials), "chosen at run time")[:200])
        elif kind == "file_server":
            self._found(hosts, path, "files served by Caddy")
        elif kind == "static_response" and not handler.get("abort"):
            for host in hosts or []:
                self._sites.skip(host.lower(), NO_SERVER)

    def _found(self, hosts, path, upstream):
        if hosts is None:
            self._sites.skip(self._listen, NO_HOST)
        for name in hosts or []:
            host = name.lower()
            if not is_exact(host):
                self._sites.skip(host, NO_HOST)
                continue
            tls = self._tls or (self._auto and name not in self._plain)
            self._sites.add(host, "https" if tls else "http", self._port, upstream, host, path)
