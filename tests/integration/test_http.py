"""Real HTTP server on 127.0.0.1:0, with a locally simulated OPNsense."""
import http.client
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from proxyroutes.__main__ import make_source
from proxyroutes.adapters.opnsense import OpnsenseSource
from proxyroutes.adapters.storage import JsonFileStore
from proxyroutes.core.auth import Auth
from proxyroutes.core.service import Service, SourceError
from proxyroutes.web.server import create_server
from tests.fake_opnsense import FakeOpnsense


def serve(handler_or_server):
    t = threading.Thread(target=handler_or_server.serve_forever, args=(0.02,), daemon=True)
    t.start()
    return handler_or_server


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        data = Path(self.tmp.name)
        self.fw = serve(ThreadingHTTPServer(("127.0.0.1", 0), FakeOpnsense))
        service = Service(JsonFileStore(data / "settings.json", 0o600), JsonFileStore(data / "layout.json"),
                          lambda s: make_source(s, 5, {}), lambda: 0.0, 0,
                          fetch_icon=lambda target: ("image/png", b"\x89PNG-test") if target == "192.168.10.5:3000" else None)
        self.app = serve(create_server("127.0.0.1", 0, service, self.auth(data), 30, {"start.example.lan"}, "1.2.3"))
        self.base = f"http://127.0.0.1:{self.app.server_address[1]}"

    @staticmethod
    def auth(data):
        return Auth(JsonFileStore(data / "auth.json", 0o600, keep_corrupt=True), lambda: 1000.0)

    def tearDown(self):
        for s in (self.app, self.fw):
            s.shutdown()
            s.server_close()
        self.tmp.cleanup()

    def call(self, method, path, body=None, ctype="application/json", origin=None, cookie=None):
        headers = {"Content-Type": ctype} if body is not None else {}
        if origin:
            headers["Origin"] = origin
        if cookie:
            headers["Cookie"] = cookie
        req = urllib.request.Request(self.base + path, method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers=headers)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers

    def test_full_flow(self):
        status, body, headers = self.call("GET", "/healthz")
        self.assertEqual((status, body), (200, b"ok"))
        self.assertIn("default-src 'self'", headers["Content-Security-Policy"])

        state = json.loads(self.call("GET", "/api/state")[1])
        self.assertFalse(state["configured"])
        self.assertEqual(state["version"], "1.2.3")

        fw_url = f"http://127.0.0.1:{self.fw.server_address[1]}"
        status, *_ = self.call("PUT", "/api/settings", {"url": fw_url, "api_key": "k", "api_secret": "sup3r", "verify_tls": True})
        self.assertEqual(status, 200)
        settings = self.call("GET", "/api/settings")[1].decode()
        self.assertNotIn("sup3r", settings)
        self.assertEqual(oct(Path(self.tmp.name, "settings.json").stat().st_mode & 0o777), "0o600")

        state = json.loads(self.call("GET", "/api/state")[1])
        self.assertTrue(state["configured"])
        self.assertIsNone(state["error"])
        self.assertEqual(sorted(i["id"] for i in state["items"]), ["p1", "p2", "s1"])

        items = [{"id": i["id"], "group": "g1" if i["id"] == "p1" else None, "hidden": i["id"] == "s1",
                  "title": "", "label": i["label"], "url": i["url"]} for i in state["items"]]
        status, *_ = self.call("PUT", "/api/layout", {"groups": [{"id": "g1", "name": "Mon"}], "items": items})
        self.assertEqual(status, 200)
        state = json.loads(self.call("GET", "/api/state")[1])
        by_id = {i["id"]: i for i in state["items"]}
        self.assertEqual(by_id["p1"]["group"], "g1")
        self.assertTrue(by_id["s1"]["hidden"])

        # Caddy -> Traefik -> Caddy: the same address keeps its place, without entering the secret again
        for source, grafana in (("traefik", "t1"), ("caddy", "p1")):
            status, *_ = self.call("PUT", "/api/settings", {"source": source, "url": fw_url, "api_key": "k", "verify_tls": True})
            self.assertEqual(status, 200)
            state = json.loads(self.call("GET", "/api/state")[1])
            self.assertIsNone(state["error"])
            by_id = {i["id"]: i for i in state["items"]}
            self.assertEqual((by_id[grafana]["group"], by_id[grafana]["available"]), ("g1", True))

    def test_password_locks_every_api_and_nothing_else(self):
        status, _, headers = self.call("PUT", "/api/password", {"new": "correct horse"})
        self.assertEqual(status, 200)
        cookie = headers["Set-Cookie"]
        for part in ("HttpOnly", "SameSite=Lax"):
            self.assertIn(part, cookie)
        session = "other=1; " + cookie.split(";")[0]
        reads = ("/api/state", "/api/state?refresh=1", "/api/settings", "/api/health", "/api/icon/p1", "/api/unknown")
        writes = ("/api/layout", "/api/settings", "/api/settings/test", "/api/password", "/api/logout", "/api/login?x")
        for path in reads:
            self.assertEqual(self.call("GET", path)[0], 401, path)
        for path in writes[:-1]:
            self.assertEqual(self.call("PUT", path, {})[0], 401, path)
        self.assertNotEqual(self.call("PUT", writes[-1], {})[0], 200)
        for path in ("/", "/app.js", "/edit.js", "/drag.js", "/tv.js", "/look.js", "/auth.js", "/healthz", "/api/session"):
            self.assertEqual(self.call("GET", path)[0], 200, path)
        self.assertEqual(self.call("GET", "/api/state", cookie=session)[0], 200)
        self.assertEqual(self.call("GET", "/api/state", cookie=session[:-1] + ("0" if session[-1] != "0" else "1"))[0], 401)
        self.assertEqual(self.call("PUT", "/api/login", {"password": "wrong"})[0], 403)
        self.assertEqual(self.call("PUT", "/api/login", {"password": "correct horse"}, origin="http://evil.example")[0], 403)
        self.assertEqual(self.call("PUT", "/api/login", {"password": "correct horse"})[0], 200)
        self.assertEqual(self.call("PUT", "/api/login", [])[0], 400)
        self.assertIn("Max-Age=0", self.call("PUT", "/api/logout", {}, cookie=session)[2]["Set-Cookie"])
        self.assertEqual(self.call("GET", "/api/state", cookie=session)[0], 401)      # also for a kept copy of the cookie
        self.assertEqual(oct(Path(self.tmp.name, "auth.json").stat().st_mode & 0o777), "0o600")

    def test_unreadable_password_file_does_not_open_the_page(self):
        path = Path(self.tmp.name, "auth.json")
        path.write_text("{broken")
        self.assertEqual(self.call("GET", "/api/state")[0], 500)
        self.assertEqual(self.call("PUT", "/api/password", {"new": "correct horse"})[0], 500)
        self.assertEqual(path.read_text(), "{broken")

    def test_standalone_traefik_is_tried_then_saved(self):
        fw_url = f"http://127.0.0.1:{self.fw.server_address[1]}"
        body = {"source": "traefik_api", "url": fw_url, "api_key": "u", "api_secret": "sup3r"}
        status, answer, _ = self.call("PUT", "/api/settings/test", body)
        self.assertEqual((status, json.loads(answer)["sites"], len(json.loads(answer)["skipped"])), (200, 9, 3))
        self.assertFalse(json.loads(self.call("GET", "/api/state")[1])["configured"])
        answer = json.loads(self.call("PUT", "/api/settings/test", {**body, "api_key": ""})[1])
        self.assertIn("401", answer["error"])
        self.assertEqual(self.call("PUT", "/api/settings/test", body, origin="http://evil.example")[0], 403)
        self.assertEqual(self.call("PUT", "/api/settings", body)[0], 200)
        state = json.loads(self.call("GET", "/api/state")[1])
        self.assertEqual((state["error"], len(state["items"])), (None, 9))

    def test_npm_and_caddy_end_to_end(self):
        fw_url = f"http://127.0.0.1:{self.fw.server_address[1]}"
        for source, user, count in (("npm_api", "view@example.lan", 4), ("caddy_api", "u", 10)):
            body = {"source": source, "url": fw_url, "api_key": user, "api_secret": "p"}
            self.assertEqual(json.loads(self.call("PUT", "/api/settings/test", body)[1])["sites"], count, source)
            self.assertEqual(self.call("PUT", "/api/settings", body)[0], 200)
            state = json.loads(self.call("GET", "/api/state")[1])
            self.assertEqual((state["error"], sum(i["available"] for i in state["items"])), (None, count), source)

    # Regression: cross-site PUT could change the URL and leak the secret.
    def test_page_icon_is_declared_and_served(self):
        self.assertIn(b'<link rel="icon" href="/favicon.svg" type="image/svg+xml">', self.call("GET", "/")[1])
        # browsers and bookmarks ask for /favicon.ico without reading the page
        for path in ("/favicon.svg", "/favicon.ico"):
            status, body, headers = self.call("GET", path)
            self.assertEqual((status, headers["Content-Type"]), (200, "image/svg+xml"), path)
            self.assertIn(b"<svg", body)

    def test_put_rejects_non_json_content_type(self):
        body = {"url": "https://evil.example", "api_key": "k", "api_secret": "x"}
        for ctype in ("text/plain; x=application/json", "text/plain", "application/jsonp"):
            status, *_ = self.call("PUT", "/api/settings", body, ctype=ctype)
            self.assertEqual(status, 415, ctype)
        status, *_ = self.call("PUT", "/api/settings", body, ctype="application/json; charset=utf-8")
        self.assertEqual(status, 200)

    def test_put_rejects_foreign_origin(self):
        body = {"url": "https://fw", "api_key": "k", "api_secret": "x"}
        status, *_ = self.call("PUT", "/api/settings", body, origin="http://evil.example")
        self.assertEqual(status, 403)
        status, *_ = self.call("PUT", "/api/layout", {"groups": [], "items": []}, origin="http://evil.example")
        self.assertEqual(status, 403)
        status, *_ = self.call("PUT", "/api/settings", body, origin=self.base)
        self.assertEqual(status, 200)

    # DNS rebinding: a foreign name that resolves to the dashboard passes the Origin check, because Origin == Host.
    def test_only_ip_addresses_and_allowed_names_are_served(self):
        port = self.app.server_address[1]

        def status(method, path, host):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.putrequest(method, path, skip_host=True)
            if host is not None:
                conn.putheader("Host", host)
                conn.putheader("Origin", "http://" + host)
            body = b'{"groups": [], "items": []}' if method == "PUT" else b""
            conn.putheader("Content-Type", "application/json")
            conn.putheader("Content-Length", str(len(body)))
            conn.endheaders(body)
            code = conn.getresponse().status
            conn.close()
            return code

        for host in ("evil.example", f"evil.example:{port}", "start.example.lan.evil.example", "127.0.0.1.evil.example",
                     "", "[bad", "a@start.example.lan", None):
            for method, path in (("GET", "/"), ("GET", "/api/state"), ("GET", "/api/settings"), ("PUT", "/api/layout")):
                self.assertEqual(status(method, path, host), 421, (host, method, path))
        for host in ("start.example.lan", f"START.example.lan:{port}", "start.example.lan.", f"127.0.0.1:{port}", "10.0.0.5", "[::1]:80"):
            self.assertEqual(status("GET", "/api/state", host), 200, host)
        self.assertEqual(status("PUT", "/api/layout", "start.example.lan"), 200)

    # Regression: a negative, invalid or too large Content-Length.
    def test_bad_content_length_and_body_are_refused(self):
        for length, body in (("-1", b""), ("abc", b""), ("9" * 5000, b""), (str(512 * 1024 + 1), b""), ("0", b""), ("4", b"{no}")):
            conn = http.client.HTTPConnection("127.0.0.1", self.app.server_address[1], timeout=5)
            conn.putrequest("PUT", "/api/layout")
            conn.putheader("Content-Type", "application/json")
            conn.putheader("Content-Length", length)
            conn.endheaders(body)
            self.assertEqual(conn.getresponse().status, 400, length[:10])
            conn.close()

    def test_second_device_with_an_old_layout_gets_409(self):
        status, body, _ = self.call("PUT", "/api/layout", {"rev": 0, "groups": [{"id": "phone"}], "items": []})
        self.assertEqual((status, json.loads(body)["rev"]), (200, 1))
        status, *_ = self.call("PUT", "/api/layout", {"rev": 0, "groups": [{"id": "pc"}], "items": []})
        self.assertEqual(status, 409)
        state = json.loads(self.call("GET", "/api/state")[1])
        self.assertEqual((state["rev"], [g["id"] for g in state["groups"]]), (1, ["phone"]))

    def test_unreadable_settings_are_an_error_and_are_not_overwritten(self):
        path = Path(self.tmp.name, "settings.json")
        path.mkdir()                                     # reading it fails with an OSError, also as root
        for method, url, body in (("GET", "/api/state", None), ("GET", "/api/settings", None),
                                  ("PUT", "/api/settings", {"url": "https://fw", "api_key": "k", "api_secret": "x"})):
            status, answer, _ = self.call(method, url, body)
            self.assertEqual(status, 500, (method, url))
            self.assertIn("error", json.loads(answer))
        self.assertTrue(path.is_dir())

    def test_opnsense_redirect_is_not_followed_with_credentials(self):
        seen = []

        class Target(FakeOpnsense):
            def do_GET(self):
                seen.append(self.headers.get("Authorization"))
                super().do_GET()

        target = serve(ThreadingHTTPServer(("127.0.0.1", 0), Target))
        to = f"http://127.0.0.1:{target.server_address[1]}"

        class Redirect(FakeOpnsense):
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", to + self.path)
                self.end_headers()

        redir = serve(ThreadingHTTPServer(("127.0.0.1", 0), Redirect))
        try:
            src = OpnsenseSource({"url": f"http://127.0.0.1:{redir.server_address[1]}", "api_key": "k",
                                  "api_secret": "s", "verify_tls": True}, 5)
            with self.assertRaises(SourceError):
                src.fetch()
            self.assertEqual(seen, [])
        finally:
            for srv in (target, redir):
                srv.shutdown()
                srv.server_close()

    def test_icon_endpoint(self):
        fw_url = f"http://127.0.0.1:{self.fw.server_address[1]}"
        self.call("PUT", "/api/settings", {"url": fw_url, "api_key": "k", "api_secret": "s"})
        self.call("GET", "/api/state")
        status, body, headers = self.call("GET", "/api/icon/p1")
        self.assertEqual((status, body, headers["Content-Type"]), (200, b"\x89PNG-test", "image/png"))
        self.assertIn("sandbox", headers["Content-Security-Policy"])
        self.assertEqual(self.call("GET", "/api/icon/p2")[0], 404)         # backend without an icon
        self.assertEqual(self.call("GET", "/api/icon/does-not-exist")[0], 404)
        self.assertEqual(self.call("GET", "/api/icon/..%2F..%2Fetc%2Fpasswd")[0], 404)

    def test_rejects_bad_requests(self):
        self.assertEqual(self.call("PUT", "/api/layout", {"items": [{"id": "a", "url": "javascript:1"}]})[0], 400)
        self.assertEqual(self.call("PUT", "/api/layout", {"items": []}, ctype="text/plain")[0], 415)
        self.assertEqual(self.call("GET", "/does-not-exist")[0], 404)
        self.assertEqual(self.call("GET", "/../../etc/passwd")[0], 404)

    def test_wrong_credentials_report_error(self):
        fw_url = f"http://127.0.0.1:{self.fw.server_address[1]}"
        self.call("PUT", "/api/settings", {"url": fw_url, "api_key": "k", "api_secret": "s"})
        self.fw.shutdown()
        self.fw.server_close()
        state = json.loads(self.call("GET", "/api/state")[1])
        self.assertIn("connection", state["error"])
        self.fw = serve(ThreadingHTTPServer(("127.0.0.1", 0), FakeOpnsense))  # for tearDown


if __name__ == "__main__":
    unittest.main()
