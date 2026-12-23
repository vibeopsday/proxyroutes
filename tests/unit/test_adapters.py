import http.client
import io
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from proxyroutes import config
from proxyroutes.adapters.opnsense import OpnsenseSource, build_url
from proxyroutes.adapters.storage import JsonFileStore
from proxyroutes.core.service import SourceError

FIX = Path(__file__).parent.parent / "fixtures"


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class FakeOpener:
    """Answers by path; an Exception value is raised."""

    def __init__(self, routes):
        self.routes, self.requests = routes, []

    def open(self, req, timeout=None):
        path = req.full_url.split("fw", 1)[1].split("?")[0]
        self.requests.append(req)
        out = self.routes[path]
        if isinstance(out, Exception):
            raise out
        return FakeResponse(json.dumps(out).encode())


def http_error(code):
    return urllib.error.HTTPError("u", code, "x", {}, None)


SETTINGS = {"url": "https://fw", "api_key": "k", "api_secret": "s"}
PROXY, SUB = ("/api/caddy/reverse_proxy/search_reverse_proxy", "/api/caddy/reverse_proxy/search_subdomain")
HANDLE = "/api/caddy/reverse_proxy/search_handle"


class BuildUrlTests(unittest.TestCase):
    def test_variants(self):
        self.assertEqual(build_url("a.lan", ""), "https://a.lan")
        self.assertEqual(build_url("a.lan", "80"), "http://a.lan")
        self.assertEqual(build_url("a.lan", "8443"), "https://a.lan:8443")
        self.assertIsNone(build_url("*.a.lan", ""))
        self.assertIsNone(build_url("", ""))


class CaddyTests(unittest.TestCase):
    def fixtures(self):
        return json.loads((FIX / "proxies.json").read_text()), json.loads((FIX / "subdomains.json").read_text())

    def handles(self):
        return json.loads((FIX / "handles.json").read_text())

    def test_fetch_filters_and_builds_cards(self):
        proxies, subs = self.fixtures()
        opener = FakeOpener({PROXY: proxies, SUB: subs, HANDLE: self.handles()})
        cards = OpnsenseSource(SETTINGS, 5, opener).fetch()
        got = {c.id: (c.label, c.url, c.upstream) for c in cards}
        self.assertEqual(got, {
            "p1": ("Grafana", "https://grafana.example.lan", "192.168.10.5:3000"),
            "p2": ("nas.example.lan", "https://nas.example.lan:8443", "nas-backend"),
            "s1": ("Files", "https://files.nas.example.lan:8443", "192.168.10.9:5000"),
        })
        self.assertTrue(opener.requests[0].get_header("Authorization").startswith("Basic "))
        self.assertEqual(opener.requests[0].get_method(), "GET")
        self.assertIn("rowCount=-1", opener.requests[0].full_url)

    def test_proxy_without_handler_is_skipped(self):
        proxies, subs = self.fixtures()
        cards = OpnsenseSource(SETTINGS, 5, FakeOpener({PROXY: proxies, SUB: subs, HANDLE: self.handles()})).fetch()
        self.assertNotIn("p5", {c.id for c in cards})
        self.assertTrue(all(c.upstream for c in cards))

    def test_falls_back_to_legacy_paths(self):
        proxies, _ = self.fixtures()
        legacy = {PROXY: http_error(404), SUB: http_error(404), HANDLE: http_error(404),
                  "/api/caddy/ReverseProxy/searchHandle": self.handles(),
                  "/api/caddy/ReverseProxy/searchReverseProxy": proxies,
                  "/api/caddy/ReverseProxy/searchSubdomain": http_error(404)}
        cards = OpnsenseSource(SETTINGS, 5, FakeOpener(legacy)).fetch()
        self.assertEqual({c.id for c in cards}, {"p1", "p2"})

    def test_missing_handle_endpoint_is_an_error_not_an_empty_dashboard(self):
        proxies, subs = self.fixtures()
        routes = {PROXY: proxies, SUB: subs, HANDLE: http_error(404), "/api/caddy/ReverseProxy/searchHandle": http_error(404)}
        with self.assertRaises(SourceError):
            OpnsenseSource(SETTINGS, 5, FakeOpener(routes)).fetch()

    def test_errors_are_translated_without_secrets(self):
        for exc, text in [(http_error(401), "authentication"),
                          (urllib.error.URLError("refused"), "connection"),
                          (http_error(500), "HTTP 500")]:
            with self.assertRaises(SourceError) as ctx:
                OpnsenseSource(SETTINGS, 5, FakeOpener({PROXY: exc})).fetch()
            self.assertIn(text, str(ctx.exception))
            self.assertNotIn("Basic", str(ctx.exception))

    def test_invalid_url_becomes_source_error(self):
        import http.client
        err = http.client.InvalidURL("URL can't contain control characters")
        with self.assertRaises(SourceError) as ctx:
            OpnsenseSource(SETTINGS, 5, FakeOpener({PROXY: err})).fetch()
        self.assertIn("URL", str(ctx.exception))

    def test_missing_plugin(self):
        routes = {PROXY: http_error(404), "/api/caddy/ReverseProxy/searchReverseProxy": http_error(404)}
        with self.assertRaises(SourceError):
            OpnsenseSource(SETTINGS, 5, FakeOpener(routes)).fetch()


SITES = "/api/traefik/site/search_item"


class TraefikTests(unittest.TestCase):
    def fetch(self, answer):
        self.opener = FakeOpener({SITES: answer})
        return OpnsenseSource({**SETTINGS, "source": "traefik"}, 5, self.opener).fetch()

    def test_fetch_filters_and_builds_cards(self):
        cards = self.fetch(json.loads((FIX / "traefik_sites.json").read_text()))
        self.assertEqual({c.id: (c.label, c.url, c.upstream) for c in cards}, {
            "t1": ("Grafana", "https://grafana.example.lan", "192.168.10.5:3000"),
            "t2": ("nas.example.lan", "https://nas.example.lan", "nas-backend:5001"),
            "t4": ("IPv6", "https://v6.example.lan", "[fd00::5]:8080"),
        })
        (request,) = self.opener.requests
        self.assertTrue(request.get_header("Authorization").startswith("Basic "))
        self.assertEqual(request.get_method(), "GET")
        self.assertIn("rowCount=-1", request.full_url)

    def test_incomplete_rows_are_skipped(self):
        good = {"uuid": "a", "enabled": "1", "Domain": "a.lan", "Host": "10.0.0.1", "Port": "80"}
        rows = [good, "x"] + [{k: v for k, v in good.items() if k != key} for key in ("uuid", "Domain", "Host", "Port")]
        self.assertEqual([c.id for c in self.fetch({"rows": rows})], ["a"])

    def test_errors_are_translated_without_secrets(self):
        for exc, text in [(http_error(401), "authentication"),
                          (http_error(403), "Traefik plugin"),
                          (http_error(404), "os-traefik"),
                          (http_error(500), "HTTP 500"),
                          (urllib.error.URLError("refused"), "connection"),
                          (http.client.InvalidURL("URL can't contain control characters"), "URL")]:
            with self.assertRaises(SourceError) as ctx:
                self.fetch(exc)
            self.assertIn(text, str(ctx.exception))
            self.assertNotIn("Basic", str(ctx.exception))

    def test_unexpected_answer_is_an_error_not_an_empty_dashboard(self):
        for answer in ({}, [], {"rows": None}):
            with self.assertRaises(SourceError):
                self.fetch(answer)


class StorageTests(unittest.TestCase):
    def test_roundtrip_mode_and_corrupt(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as d:
            store = JsonFileStore(Path(d) / "s.json", mode=0o600)
            self.assertIsNone(store.load())
            store.save({"a": "é"})
            self.assertEqual(store.load(), {"a": "é"})
            self.assertEqual(os.stat(Path(d) / "s.json").st_mode & 0o777, 0o600)
            (Path(d) / "s.json").write_text("{not json")
            self.assertIsNone(store.load())
            self.assertTrue((Path(d) / "s.json.bad").exists())
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ["s.json.bad"])

    # Regression: a passing disk error must not set a good file aside.
    def test_read_error_keeps_the_file(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as d:
            store = JsonFileStore(Path(d) / "s.json")
            store.save({"a": 1})
            with mock.patch("builtins.open", side_effect=OSError(5, "Input/output error")):
                with self.assertRaises(OSError):
                    store.load()
            self.assertEqual([p.name for p in Path(d).iterdir()], ["s.json"])
            self.assertEqual(store.load(), {"a": 1})


class ConfigTests(unittest.TestCase):
    def test_valid_and_invalid(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as d:
            env = {"DATA_DIR": d, "BIND_ADDR": "127.0.0.1", "PORT": "8080",
                   "POLL_SECONDS": "30", "CACHE_SECONDS": "5", "OPNSENSE_TIMEOUT": "10", "HEALTH_TIMEOUT": "3",
                   "ALLOWED_HOSTS": "start.example.lan, Other.lan"}
            self.assertEqual(config.load(env).port, 8080)
            self.assertEqual(config.load(env).allowed_hosts, {"start.example.lan", "other.lan", "localhost"})
            for key, bad in [("PORT", "abc"), ("PORT", "0"), ("DATA_DIR", d + "/does-not-exist"), ("BIND_ADDR", ""),
                             ("ALLOWED_HOSTS", "https://a.lan"),
                             ("ALLOWED_HOSTS", "a.lan:80"), ("ALLOWED_HOSTS", "*")]:
                with self.assertRaises(config.ConfigError):
                    config.load({**env, key: bad})
            # Only the paths inside the image are mandatory; without names, only IP addresses and localhost work.
            cfg = config.load({**{k: env[k] for k in ("DATA_DIR", "BIND_ADDR", "PORT")}, "ALLOWED_HOSTS": "", "POLL_SECONDS": ""})
            self.assertEqual((cfg.poll_seconds, cfg.cache_seconds, cfg.source_timeout, cfg.health_timeout, cfg.allowed_hosts),
                             (30, 5, 10, 3, {"localhost"}))
            self.assertEqual(cfg.version, "dev")
            (Path(d) / "VERSION").write_text("1.2.3\n")
            self.assertEqual(config.load({**env, "VERSION_FILE": d + "/VERSION"}).version, "1.2.3")
            with self.assertRaises(config.ConfigError):
                config.load({**env, "VERSION_FILE": d + "/missing"})
            old = config.load({**env, "OPNSENSE_TIMEOUT": "7"})               # the name used before 1.7.0
            self.assertEqual((old.source_timeout, config.load({**env, "SOURCE_TIMEOUT": "8"}).source_timeout), (7, 8))


if __name__ == "__main__":
    unittest.main()
