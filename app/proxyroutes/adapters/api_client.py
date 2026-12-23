"""JSON calls to the configured proxy, shared by the sources. Everything is read with GET; the only
POST is the login of Nginx Proxy Manager, which has no other way in."""
import base64
import http.client
import json
import ssl
import urllib.error
import urllib.request

from ..core.service import SourceError


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the Authorization header to another address: report it instead."""
    def redirect_request(self, *args, **kwargs):
        return None


class ApiClient:
    def __init__(self, settings, timeout, opener=None):
        self._base = settings["url"].rstrip("/")
        self._timeout = timeout
        self.authorization = None
        if settings.get("api_key"):
            token = f"{settings['api_key']}:{settings.get('api_secret', '')}".encode()
            self.authorization = "Basic " + base64.b64encode(token).decode()
        if opener is None:
            ctx = ssl.create_default_context()
            if not settings.get("verify_tls", True):
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
            opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx), _NoRedirect)
        self._opener = opener

    def get(self, path):
        """-> (JSON data, response headers). HTTPError is left to the caller: its meaning depends on the API."""
        return self._call(path, "GET", None)

    def post(self, path, body):
        return self._call(path, "POST", json.dumps(body).encode())

    def _call(self, path, method, body):
        headers = {"Accept": "application/json"}
        if self.authorization:
            headers["Authorization"] = self.authorization
        if body is not None:
            headers["Content-Type"] = "application/json"
        try:
            req = urllib.request.Request(self._base + path, data=body, method=method, headers=headers)
            with self._opener.open(req, timeout=self._timeout) as resp:
                return json.loads(resp.read(10_000_000)), getattr(resp, "headers", {})
        except urllib.error.HTTPError:
            raise
        except (urllib.error.URLError, OSError) as exc:
            raise SourceError(f"connection failed: {getattr(exc, 'reason', exc)}")
        except json.JSONDecodeError:
            raise SourceError("the answer is not JSON (check the URL in Settings)")
        except (ValueError, http.client.HTTPException) as exc:
            raise SourceError(f"invalid request (check the URL in Settings): {exc}")
