"""Nginx Proxy Manager, read through its own API. The only place that knows its endpoints and fields."""
import urllib.error

from ..core.service import SourceError
from .api_client import ApiClient
from .sites import NO_HOST, SiteList, is_exact


class NpmSource:
    def __init__(self, settings, timeout, tokens, opener=None):
        """`tokens` is kept by the caller between reads, so that not every read is a login."""
        self._client = ApiClient(settings, timeout, opener)
        self._account = (settings["url"], settings["api_key"], settings["api_secret"])
        self._tokens = tokens
        self.skipped = []    # (domain, reason) of the last fetch

    def _login(self):
        self._client.authorization = None
        try:
            answer, _ = self._client.post("/api/tokens", {"identity": self._account[1], "secret": self._account[2]})
        except urllib.error.HTTPError as exc:
            if exc.code in (400, 401, 403):
                raise SourceError(f"Nginx Proxy Manager refused the email and password (HTTP {exc.code})")
            raise SourceError(self._explain(exc.code))
        token = answer.get("token") if isinstance(answer, dict) else None
        if not isinstance(token, str) or not token.isascii() or not token.isprintable():
            raise SourceError("Nginx Proxy Manager gave no access: use an account without two-factor login")
        self._tokens.clear()       # only the account in use
        self._tokens[self._account] = token
        return token

    @staticmethod
    def _explain(code):
        if code == 403:
            return "this account may not see the proxy hosts (HTTP 403): give it the View permission for them"
        if code == 404 or code in (301, 302, 303, 307, 308):
            return f"no Nginx Proxy Manager at this address (HTTP {code}): enter its admin address, usually on port 81"
        return f"Nginx Proxy Manager responded with HTTP {code}"

    def _hosts(self):
        stored = self._tokens.get(self._account)
        self._client.authorization = "Bearer " + (stored or self._login())
        try:
            return self._client.get("/api/nginx/proxy-hosts")[0]
        except urllib.error.HTTPError as exc:
            if not stored:
                raise SourceError(self._explain(exc.code))
        # An expired token is not always a 401 (an invalid one gives 500): log in once more before giving up.
        self._client.authorization = "Bearer " + self._login()
        try:
            return self._client.get("/api/nginx/proxy-hosts")[0]
        except urllib.error.HTTPError as exc:
            raise SourceError(self._explain(exc.code))

    def fetch(self):
        rows, sites = self._hosts(), SiteList()
        if not isinstance(rows, list):
            raise SourceError("unexpected answer from Nginx Proxy Manager (check the URL in Settings)")
        for row in rows:
            names = row.get("domain_names") if isinstance(row, dict) else None
            for name in names if isinstance(names, list) else []:
                host = str(name).strip().lower()
                if not row.get("enabled", True):
                    sites.skip(host, "turned off in Nginx Proxy Manager")
                elif not is_exact(host):
                    sites.skip(host, NO_HOST)
                else:
                    scheme, port = ("https", "443") if row.get("certificate_id") else ("http", "80")
                    sites.add(host, scheme, port, f"{row.get('forward_host') or '?'}:{row.get('forward_port') or '?'}", host)
        self.skipped = sites.skipped()
        return sites.cards()
