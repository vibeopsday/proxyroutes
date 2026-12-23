import io
import json
import unittest
import urllib.error
from pathlib import Path

from proxyroutes.adapters.traefik import TraefikSource, rule_hosts
from proxyroutes.core.service import SourceError

ANSWERS = json.loads((Path(__file__).parent.parent / "fixtures" / "traefik_api.json").read_text())   # from Traefik 3.8.3
SETTINGS = {"source": "traefik_api", "url": "http://proxy:8080"}
ROUTERS, SERVICES, ENTRYPOINTS = "/api/http/routers", "/api/http/services", "/api/entrypoints"


class Answer(io.BytesIO):
    headers = {}


class FakeOpener:
    """Serves lists in pages of `page` elements, like Traefik; an Exception value is raised."""

    def __init__(self, routes, page=100):
        self.routes, self.page, self.requests = routes, page, []

    def open(self, req, timeout=None):
        self.requests.append(req)
        path, _, query = req.full_url.removeprefix("http://proxy:8080").partition("?")
        out = self.routes[path]
        if isinstance(out, Exception):
            raise out
        number = int(query.rpartition("page=")[2])
        start = (number - 1) * self.page
        body = Answer(json.dumps(out[start:start + self.page] if isinstance(out, list) else out).encode())
        body.headers = {"X-Next-Page": str(number + 1 if start + self.page < len(out) else 1)}
        return body


def http_error(code):
    return urllib.error.HTTPError("u", code, "x", {}, None)


def router(**over):
    return {"name": "r@docker", "provider": "docker", "status": "enabled", "service": "s", "using": ["websecure"],
            "tls": {}, "rule": "Host(`a.example.lan`)", **over}


class TraefikApiTests(unittest.TestCase):
    def source(self, routers=None, settings=SETTINGS, page=100):
        self.opener = FakeOpener({**ANSWERS, **({ROUTERS: routers} if routers is not None else {})}, page)
        return TraefikSource(settings, 5, self.opener)

    def url(self, *routers):
        (card,) = self.source(list(routers)).fetch()
        return card.url

    def test_real_answers(self):
        source = self.source()
        self.assertEqual({c.id: (c.url, c.upstream) for c in source.fetch()}, {
            "a.example.lan": ("http://a.example.lan", "tr-back:8000"),
            "b.example.lan": ("http://b.example.lan", "tr-back:8000"),
            "alt.example.lan": ("https://alt.example.lan:8443", "tr-none:81"),
            "defep.example.lan": ("http://defep.example.lan", "tr-back:8000"),        # weighted: its first service
            "down.example.lan": ("http://down.example.lan", "tr-none:81"),
            "photos.example.lan": ("https://photos.example.lan", "tr-back:8000"),     # not the redirecting http router
            "tlsdef.example.lan": ("https://tlsdef.example.lan:9443", "tr-none:81"),
            "tools.example.lan": ("https://tools.example.lan/api", "tr-back:8000"),
            "traefik.example.lan": ("http://traefik.example.lan", "api@internal"),
        })
        self.assertEqual([name for name, _ in source.skipped], ["broken@file", "onlypath@file", "wild@file"])
        self.assertIn("does not exist", source.skipped[0][1])
        self.assertTrue(all(c.check_url == c.url for c in source.fetch()))

    def test_all_pages_are_read(self):
        self.assertEqual(len(self.source(page=2).fetch()), 9)

    def test_credentials_are_sent_only_when_set(self):
        self.source().fetch()
        self.assertTrue(all(r.get_header("Authorization") is None and r.get_method() == "GET" for r in self.opener.requests))
        self.source(settings={**SETTINGS, "api_key": "u", "api_secret": "p"}).fetch()
        self.assertTrue(all(r.get_header("Authorization") == "Basic dTpw" for r in self.opener.requests))

    def test_whole_site_wins_over_a_path(self):
        self.assertEqual(self.url(router(rule="Host(`a.example.lan`) && PathPrefix(`/api`)"), router(name="z@docker")),
                         "https://a.example.lan")

    # Kubernetes and rootless installs listen on 8000/8443 inside and publish 80/443.
    def test_web_and_websecure_mean_the_standard_ports(self):
        self.opener = FakeOpener({**ANSWERS, ROUTERS: [router()], ENTRYPOINTS: [{"name": "websecure", "address": ":8443"}]})
        self.assertEqual(TraefikSource(SETTINGS, 5, self.opener).fetch()[0].url, "https://a.example.lan")

    def test_rule_hosts(self):
        for rule, hosts in (("Host(`a.lan`, `b.lan`)", ["a.lan", "b.lan"]), ("Host(`A.lan`)", ["a.lan"]),
                            ("!Host(`a.lan`) && Host(`b.lan`)", ["b.lan"]), ("HostRegexp(`a.lan`)", []),
                            ("HostSNI(`a.lan`)", []), ("Host(`*.lan`)", []), ("Host(`a.lan/x`)", []),
                            ("Host(`" + "a" * 201 + "`)", []), ("", [])):
            self.assertEqual(rule_hosts(rule), hosts, rule)

    def test_malformed_elements_are_skipped(self):
        bad = ["x", {}, router(rule=5), router(name=None), router(using="x", rule="Host(`b.lan`)")]
        self.assertEqual([c.id for c in self.source(bad + [router()]).fetch()], ["a.example.lan"])

    def test_errors_say_what_to_do_without_secrets(self):
        settings = {**SETTINGS, "api_key": "u", "api_secret": "sup3r"}
        for answer, text in ((http_error(401), "user and password"), (http_error(403), "403"), (http_error(404), "/dashboard"),
                             (http_error(302), "redirects"), (http_error(500), "HTTP 500"),
                             (urllib.error.URLError("refused"), "connection"), ({"a": 1}, "unexpected")):
            source = TraefikSource(settings, 5, FakeOpener({**ANSWERS, ROUTERS: answer}))
            with self.assertRaises(SourceError) as ctx:
                source.fetch()
            self.assertIn(text, str(ctx.exception))
            self.assertNotIn("sup3r", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
