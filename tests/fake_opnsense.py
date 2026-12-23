"""Simulated OPNsense (only the endpoints of os-caddy and os-traefik) and of the standalone proxies, from the fixtures.

Used by the integration tests and by scripts/verify-release.sh:
  python tests/fake_opnsense.py <port>
"""
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

FIX = Path(__file__).parent / "fixtures"
ROUTES = {"/api/caddy/reverse_proxy/search_reverse_proxy": "proxies.json",
          "/api/caddy/reverse_proxy/search_subdomain": "subdomains.json",
          "/api/caddy/reverse_proxy/search_handle": "handles.json",
          "/api/traefik/site/search_item": "traefik_sites.json",
          "/config/apps/http": "caddy_http.json"}
NPM_TOKEN = "fake-npm-token"

TRAEFIK_API = json.loads((FIX / "traefik_api.json").read_text())


class FakeOpnsense(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _answer(self, status, body):
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        login = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        good = self.path == "/api/tokens" and login == {"identity": "view@example.lan", "secret": "p"}
        self._answer(200 if good else 400, json.dumps({"token": NPM_TOKEN} if good else {}).encode())

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/nginx/proxy-hosts":
            good = self.headers.get("Authorization") == "Bearer " + NPM_TOKEN
            return self._answer(200 if good else 403, (FIX / "npm_proxy_hosts.json").read_bytes() if good else b"{}")
        name = ROUTES.get(path) or (path in TRAEFIK_API)
        if not name or not self.headers.get("Authorization", "").startswith("Basic "):
            self.send_response(401 if name else 404)
            self.end_headers()
            return
        body = json.dumps(TRAEFIK_API[path]).encode() if name is True else (FIX / name).read_bytes()
        self._answer(200, body)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", int(sys.argv[1])), FakeOpnsense).serve_forever()
