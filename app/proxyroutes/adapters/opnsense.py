"""OPNsense client (os-caddy or os-traefik plugin), strictly read-only (GET only, Basic auth with key/secret).

The only place that knows the API endpoints and fields.
"""
import re
import urllib.error

from ..core.layout import Card
from ..core.service import SourceError
from ..core.settings import DEFAULT_SOURCE
from .api_client import ApiClient

# Caddy: (new variant, old variant); newer versions use snake_case, older ones CamelCase
PROXY_PATHS = ("/api/caddy/reverse_proxy/search_reverse_proxy",
               "/api/caddy/ReverseProxy/searchReverseProxy")
SUBDOMAIN_PATHS = ("/api/caddy/reverse_proxy/search_subdomain",
                   "/api/caddy/ReverseProxy/searchSubdomain")
HANDLE_PATHS = ("/api/caddy/reverse_proxy/search_handle",
                "/api/caddy/ReverseProxy/searchHandle")
TRAEFIK_SITE_PATHS = ("/api/traefik/site/search_item",)
TRAEFIK_DOMAIN = re.compile(r"[A-Za-z0-9._-]{1,253}")
QUERY = "?current=1&rowCount=-1&searchPhrase="


def build_url(domain, port):
    """Build the shortcut URL; None for domains without a useful link (wildcard)."""
    domain = (domain or "").strip()
    if not domain or "*" in domain or " " in domain:
        return None
    port = (port or "").strip()
    if port == "80":
        return f"http://{domain}"
    if port in ("", "443"):
        return f"https://{domain}"
    return f"https://{domain}:{port}"


def _enabled(row):
    return str(row.get("enabled", "1")) not in ("0", "false", "False", "")


def _traefik_card(row):
    """Card for one site of os-traefik; None if it is disabled or incomplete."""
    uuid, domain, host, port = (str(row.get(k) or "").strip() for k in ("uuid", "Domain", "Host", "Port"))
    if not _enabled(row) or not (uuid and host and port) or not TRAEFIK_DOMAIN.fullmatch(domain):
        return None
    if ":" in host:
        host = f"[{host.strip('[]')}]"   # IPv6
    # the plugin serves every site over HTTPS on the standard port
    return Card(uuid, str(row.get("description") or domain), f"https://{domain}", f"{host}:{port}")


class OpnsenseSource:
    skipped = ()    # nothing to report: OPNsense itself shows which sites are off or incomplete

    def __init__(self, settings, timeout, opener=None):
        self._client = ApiClient(settings, timeout, opener)
        self._plugin = settings.get("source", DEFAULT_SOURCE)   # "caddy" | "traefik"

    def _rows(self, paths, optional=False):
        """Try the paths in turn; 404 = that API variant is missing."""
        for path in paths:
            try:
                data, _ = self._client.get(path + QUERY)
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    continue
                if exc.code == 401:
                    raise SourceError("OPNsense rejected the authentication (HTTP 401)")
                if exc.code == 403:
                    raise SourceError("OPNsense refused access (HTTP 403): the API key's user needs the privilege "
                                      f"for the {self._plugin.capitalize()} plugin")
                raise SourceError(f"OPNsense responded with HTTP {exc.code}")
            rows = data.get("rows") if isinstance(data, dict) else None
            if not isinstance(rows, list):
                raise SourceError("unexpected OPNsense response (missing 'rows')")
            return [r for r in rows if isinstance(r, dict)]
        if optional:
            return []
        raise SourceError(f"the {self._plugin.capitalize()} endpoint does not exist (is the os-{self._plugin} plugin installed?)")

    def _upstreams(self):
        """proxy/subdomain uuid -> destination "ip:port" (first enabled handle). Mandatory endpoint."""
        out = {}
        for row in self._rows(HANDLE_PATHS):
            domain = row.get("ToDomain") or row.get("toDomain")
            if not domain or not _enabled(row):
                continue
            port = row.get("ToPort") or row.get("toPort") or ""
            # a subdomain handle belongs to the subdomain, not to the parent proxy
            key = row.get("subdomain") or row.get("reverse")
            if key:
                out.setdefault(str(key), f"{domain}:{port}" if port else str(domain))
        return out

    def fetch(self):
        if self._plugin == "traefik":
            return [card for card in map(_traefik_card, self._rows(TRAEFIK_SITE_PATHS)) if card]
        return self._fetch_caddy()

    def _fetch_caddy(self):
        cards, ports = [], {}
        proxies = self._rows(PROXY_PATHS)
        upstreams = self._upstreams()
        for row in proxies:
            uuid = str(row.get("uuid", ""))
            domain = row.get("FromDomain") or row.get("fromDomain")
            port = row.get("FromPort") or row.get("fromPort") or ""
            ports[uuid] = port
            url = build_url(domain, port)
            # no handler means no destination: the address is not shown
            if uuid and url and _enabled(row) and uuid in upstreams:
                label = row.get("Description") or row.get("description") or domain
                cards.append(Card(uuid, str(label), url, upstreams[uuid]))
        for row in self._rows(SUBDOMAIN_PATHS, optional=True):
            uuid = str(row.get("uuid", ""))
            parent = str(row.get("reverse", ""))
            domain = row.get("FromDomain") or row.get("fromDomain")
            url = build_url(domain, ports.get(parent, ""))
            upstream = upstreams.get(uuid) or upstreams.get(parent)
            if uuid and url and _enabled(row) and upstream:
                label = row.get("Description") or row.get("description") or domain
                cards.append(Card(uuid, str(label), url, upstream))
        return cards
