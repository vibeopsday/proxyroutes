import json
import unittest
import urllib.error
from pathlib import Path

from proxyroutes.adapters.caddy import CaddySource
from proxyroutes.adapters.npm import NpmSource
from proxyroutes.core.service import SourceError
from tests.unit.test_traefik_api import Answer, http_error

FIX = Path(__file__).parent.parent / "fixtures"
HOSTS = json.loads((FIX / "npm_proxy_hosts.json").read_text())      # from Nginx Proxy Manager 2.17.1
CADDY = json.loads((FIX / "caddy_http.json").read_text())           # from Caddy 2.11.9
NPM = {"source": "npm_api", "url": "http://proxy:81", "api_key": "view@example.lan", "api_secret": "sup3r"}
LOGIN, LIST = "/api/tokens", "/api/nginx/proxy-hosts"


class FakeOpener:
    """Each path has a list of answers, used in turn (the last one stays); an Exception value is raised."""

    def __init__(self, **answers):
        self.answers, self.requests = {"/" + k: v for k, v in answers.items()}, []

    def open(self, req, timeout=None):
        self.requests.append(req)
        turns = self.answers["/" + req.full_url.rpartition("/")[2]]
        out = turns.pop(0) if len(turns) > 1 else turns[0]
        if isinstance(out, Exception):
            raise out
        return Answer(json.dumps(out).encode())

    def calls(self):
        return [(r.get_method(), "/" + r.full_url.split("/", 3)[3]) for r in self.requests]


def npm(tokens=None, login=({"token": "t1"},), hosts=(HOSTS,)):
    opener = FakeOpener(**{"tokens": list(login), "proxy-hosts": list(hosts)})
    return NpmSource(NPM, 5, {} if tokens is None else tokens, opener), opener


class NpmTests(unittest.TestCase):
    def test_real_answer(self):
        source, opener = npm()
        self.assertEqual({c.id: (c.url, c.upstream, c.check_url) for c in source.fetch()}, {
            "photos.example.lan": ("https://photos.example.lan", "npm-back:8000", "https://photos.example.lan"),
            "a.example.lan": ("http://a.example.lan", "npm-back:8000", "http://a.example.lan"),
            "b.example.lan": ("http://b.example.lan", "npm-back:8000", "http://b.example.lan"),
            "down.example.lan": ("http://down.example.lan", "npm-none:81", "http://down.example.lan"),
        })
        self.assertEqual([n for n, _ in source.skipped], ["*.wild.example.lan", "off.example.lan"])
        self.assertEqual(opener.calls(), [("POST", LOGIN), ("GET", LIST)])
        self.assertIsNone(opener.requests[0].get_header("Authorization"))          # not the password as Basic
        self.assertEqual(opener.requests[1].get_header("Authorization"), "Bearer t1")

    def test_login_is_reused_between_reads(self):
        tokens = {}
        npm(tokens)[0].fetch()
        source, opener = npm(tokens)
        source.fetch()
        self.assertEqual(opener.calls(), [("GET", LIST)])

    def test_expired_token_logs_in_once_more(self):
        account = (NPM["url"], NPM["api_key"], NPM["api_secret"])
        tokens = {account: "old"}
        source, opener = npm(tokens, hosts=(http_error(500), HOSTS))               # what 2.17.1 answers to a bad token
        self.assertEqual(len(source.fetch()), 4)
        self.assertEqual((opener.calls(), tokens), ([("GET", LIST), ("POST", LOGIN), ("GET", LIST)], {account: "t1"}))
        source, opener = npm({account: "old"}, hosts=(http_error(500),))
        with self.assertRaises(SourceError):
            source.fetch()
        self.assertEqual(len(opener.requests), 3)

    def test_token_of_another_account_is_not_used(self):
        source, opener = npm({("http://other", "x", "y"): "foreign"})
        source.fetch()
        self.assertEqual(opener.requests[1].get_header("Authorization"), "Bearer t1")

    def test_errors_say_what_to_do_without_secrets(self):
        for login, hosts, text in ((http_error(400), HOSTS, "email and password"), (http_error(404), HOSTS, "port 81"),
                                   ({"requires_2fa": True}, HOSTS, "two-factor"), ({"token": "a\r\nb"}, HOSTS, "no access"),
                                   ({"token": "t"}, http_error(403), "View permission"), ({"token": "t"}, {}, "unexpected"),
                                   (urllib.error.URLError("refused"), HOSTS, "connection")):
            with self.assertRaises(SourceError) as ctx:
                npm(login=(login,), hosts=(hosts,))[0].fetch()
            self.assertIn(text, str(ctx.exception))
            self.assertNotIn("sup3r", str(ctx.exception))

    def test_malformed_rows_are_skipped(self):
        self.assertEqual(npm(hosts=(["x", {}, {"domain_names": "a"}, {"domain_names": [None, 5]}],))[0].fetch()[0].id, "5")


class CaddyTests(unittest.TestCase):
    def fetch(self, answer, **settings):
        self.opener = FakeOpener(http=[answer])
        self.source = CaddySource({"url": "http://proxy:2020", **settings}, 5, self.opener)
        return self.source.fetch()

    def urls(self, **server):
        return [c.url for c in self.fetch({"servers": {"s": server}})]

    def test_real_answer(self):
        self.assertEqual({c.id: (c.url, c.upstream) for c in self.fetch(CADDY)}, {
            "photos.example.lan": ("https://photos.example.lan", "cad-back:8000"),
            "a.example.lan": ("https://a.example.lan", "cad-back:8000"),            # not its /api/* server
            "b.example.lan": ("https://b.example.lan", "cad-back:8000"),
            "plain.example.lan": ("http://plain.example.lan", "cad-back:8000"),
            "ports.example.lan": ("http://ports.example.lan:8081", "cad-back:8000"),
            "alt.example.lan": ("https://alt.example.lan:8443", "cad-back:9443"),
            "w.wild.example.lan": ("https://w.wild.example.lan", "cad-back:8000"),
            "down.example.lan": ("https://down.example.lan", "cad-none:81"),
            "tools.example.lan": ("https://tools.example.lan/api", "cad-back:8000"),
            "static.example.lan": ("https://static.example.lan", "files served by Caddy"),
        })
        self.assertEqual([n for n, _ in self.source.skipped], [":2020", "old.example.lan"])
        self.assertEqual(self.opener.calls(), [("GET", "/config/apps/http")])      # never the rest: it can hold secrets

    def test_scheme_follows_automatic_https(self):
        routes = [{"match": [{"host": ["a.lan"]}], "handle": [{"handler": "reverse_proxy", "upstreams": [{"dial": "x:1"}]}]}]
        off = {"automatic_https": {"disable": True}}
        self.assertEqual(self.urls(listen=[":443"], routes=routes, tls_connection_policies=[{}], **off), ["https://a.lan"])
        self.assertEqual(self.urls(listen=[":8081"], routes=routes, **off), ["http://a.lan:8081"])
        self.assertEqual(self.urls(listen=["tcp/0.0.0.0:80", ":443"], routes=routes), ["https://a.lan"])
        self.assertEqual(self.urls(listen=["unix//run/x.sock", "udp/:443"], routes=routes), [])
        (card,) = self.fetch({"http_port": 8080, "https_port": 8443, "servers": {"s": {"listen": [":8443"], "routes": routes}}})
        self.assertEqual(card.url, "https://a.lan")

    def test_malformed_or_endless_configuration(self):
        deep = {"handler": "reverse_proxy"}
        for _ in range(100):
            deep = {"handler": "subroute", "routes": [{"handle": [deep]}]}
        for routes in (None, "x", [5, {"handle": 5, "match": 5}, {"match": [{"host": 5}], "handle": [{"handler": "file_server"}]}], [{"handle": [deep]}]):
            self.assertEqual(self.urls(listen=[":443"], routes=routes), [], routes if not routes else "nested")
        for answer in (None, {}, {"servers": []}, {"servers": {"s": 5}}):
            self.assertEqual(self.fetch(answer), [])

    def test_errors_say_what_to_do(self):
        for answer, text in ((http_error(400), "no web sites"), (http_error(401), "password"), (http_error(403), "README"),
                             (http_error(404), "admin API"), ([], "unexpected")):
            with self.assertRaises(SourceError) as ctx:
                self.fetch(answer)
            self.assertIn(text, str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
