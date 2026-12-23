"""Standalone Traefik, read through its own API (GET only). The only place that knows its endpoints and fields."""
import re
import urllib.error
from urllib.parse import urlsplit

from ..core.service import SourceError
from .api_client import ApiClient
from .sites import NO_HOST, SiteList, is_exact

MAX_PAGES = 100
QUOTED = r"""(?:`[^`]*`|"[^"]*")"""
HOST = re.compile(rf"(!\s*)?\bHost\(\s*({QUOTED}(?:\s*,\s*{QUOTED})*)\s*\)", re.I)
PATH = re.compile(rf"(?<!!)\bPath(?:Prefix)?\(\s*({QUOTED})", re.I)
# These two names mean the standard ports by convention. Kubernetes and rootless installs listen
# on 8000/8443 inside and publish 80/443, which the API does not show.
STANDARD = {"web": "80", "websecure": "443"}


def rule_hosts(rule):
    """Exact host names of a rule; wildcards, expressions and negated hosts give none."""
    names = [name[1:-1].lower() for no, args in HOST.findall(rule) if not no for name in re.findall(QUOTED, args)]
    return [name for name in names if is_exact(name)]


def _rule_path(rule):
    """None if the rule takes the whole site; otherwise the path to open ("" when it is not a path limit)."""
    if not re.sub(r"[\s()|&]", "", HOST.sub("", rule)):
        return None
    found = PATH.search(rule)
    return found.group(1)[1:-1] if found else ""


def _text(row, key):
    value = row.get(key)
    return value if isinstance(value, str) else ""


class TraefikSource:
    def __init__(self, settings, timeout, opener=None):
        self._client = ApiClient(settings, timeout, opener)
        self.skipped = []    # (router name, reason) of the last fetch

    def _list(self, path):
        rows, page = [], 1
        for _ in range(MAX_PAGES):
            try:
                data, headers = self._client.get(f"{path}?per_page=100&page={page}")
            except urllib.error.HTTPError as exc:
                raise SourceError(self._explain(exc.code))
            if not isinstance(data, list):
                raise SourceError("unexpected answer from Traefik (check the URL in Settings)")
            rows += [row for row in data if isinstance(row, dict)]
            following = str(headers.get("X-Next-Page") or "")
            if not following.isdecimal() or int(following) <= page:    # the last page points back to 1
                break
            page = int(following)
        return rows

    @staticmethod
    def _explain(code):
        if code == 401:
            return "Traefik refused the user and password (HTTP 401)"
        if code == 404:
            return "no Traefik API at this address (HTTP 404): enable the API, and enter the address without /dashboard"
        if code in (301, 302, 303, 307, 308):
            return f"the address redirects (HTTP {code}): enter the final address, or the one without a login page"
        return f"Traefik responded with HTTP {code}"

    def fetch(self):
        ports = {}
        for entry in self._list("/api/entrypoints"):
            port = re.search(r":(\d+)(?:/\w+)?$", _text(entry, "address"))
            if port:
                ports[_text(entry, "name")] = port.group(1)
        ports.update({name: port for name, port in STANDARD.items() if name in ports})
        services = {_text(row, "name"): row for row in self._list("/api/http/services")}
        sites = SiteList()
        for row in self._list("/api/http/routers"):
            name = _text(row, "name")
            if not name or row.get("provider") == "internal":
                continue
            hosts, addresses = rule_hosts(_text(row, "rule")), self._addresses(row, ports)
            if row.get("status") == "disabled":
                errors = row.get("error")
                why = errors[0] if isinstance(errors, list) and errors else "no reason given"
                sites.skip(name, f"disabled by Traefik: {why}")
            elif not hosts:
                sites.skip(name, NO_HOST)
            elif not addresses:
                sites.skip(name, "no known entry point")
            else:
                path, upstream = _rule_path(_text(row, "rule")), self._upstream(row, services)
                for host in hosts:
                    for scheme, port in addresses:
                        sites.add(host, scheme, port, upstream, name.partition("@")[0], path)
        self.skipped = sites.skipped()
        return sites.cards()

    @staticmethod
    def _addresses(row, ports):
        """[(scheme, port)] for every entry point of a router."""
        names = row.get("using") or row.get("entryPoints")
        scheme = "https" if row.get("tls") is not None else "http"
        known = [ports.get(name) for name in names if isinstance(name, str)] if isinstance(names, list) else []
        return [(scheme, port) for port in known if port]

    @staticmethod
    def _upstream(row, services):
        """"host:port" of the first server; the service name when there is none (e.g. api@internal)."""
        def find(name, provider, depth=0):
            full = name if "@" in name else f"{name}@{provider}"    # the API leaves out the router's own provider
            service = services.get(full, {})
            balancer, weighted = service.get("loadBalancer"), service.get("weighted")
            servers = balancer.get("servers") if isinstance(balancer, dict) else None
            for server in servers if isinstance(servers, list) else []:
                try:
                    address = urlsplit(_text(server, "url")).netloc.rpartition("@")[2]
                except (ValueError, AttributeError):
                    continue
                if address:
                    return address
            children = weighted.get("services") if isinstance(weighted, dict) else None
            for child in children if isinstance(children, list) and depth < 5 else []:
                address = find(_text(child, "name"), _text(service, "provider"), depth + 1) if isinstance(child, dict) else ""
                if address:
                    return address
            return ""
        name = _text(row, "service")
        return find(name, _text(row, "provider")) or name
