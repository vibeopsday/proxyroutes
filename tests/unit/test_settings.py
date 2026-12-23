import unittest

from proxyroutes.core import settings
from proxyroutes.core.layout import Card, LayoutError
from tests.unit.test_core import CONFIGURED, FakeSource, make_service

TRAEFIK = {"source": "traefik_api", "url": "http://proxy:8080"}


class ResolveTests(unittest.TestCase):
    def test_traefik_needs_only_an_address(self):
        new = settings.resolve(TRAEFIK, {})
        self.assertTrue(settings.is_configured(new))
        self.assertFalse(settings.is_configured({**new, "source": "traefik"}))   # the OPNsense plugin needs a key

    def test_user_and_password_go_together(self):
        with self.assertRaises(LayoutError):
            settings.resolve({**TRAEFIK, "api_key": "u"}, {})
        old = settings.resolve({**TRAEFIK, "api_key": "u", "api_secret": "p"}, {})
        self.assertEqual(settings.resolve({**TRAEFIK, "api_key": "u"}, old)["api_secret"], "p")
        self.assertEqual(settings.resolve(TRAEFIK, old)["api_secret"], "")       # no user: the password is forgotten

    # The OPNsense secret must never reach another kind of server, even at the same address.
    def test_secret_does_not_follow_to_another_kind(self):
        with self.assertRaises(LayoutError):
            settings.resolve({**TRAEFIK, "url": "https://fw", "api_key": "k"}, CONFIGURED)
        self.assertEqual(settings.resolve({**TRAEFIK, "url": "https://fw"}, CONFIGURED)["api_secret"], "")
        old = settings.resolve({**TRAEFIK, "api_key": "u", "api_secret": "p"}, {})
        with self.assertRaises(LayoutError):
            settings.resolve({"source": "caddy", "url": old["url"], "api_key": "k"}, old)

    def test_npm_needs_a_login_and_caddy_does_not(self):
        npm = settings.resolve({"source": "npm_api", "url": "http://npm:81"}, {})
        self.assertFalse(settings.is_configured(npm))
        self.assertTrue(settings.is_configured({**npm, "api_key": "a@example.lan", "api_secret": "p"}))
        self.assertTrue(settings.is_configured(settings.resolve({"source": "caddy_api", "url": "http://caddy:2020"}, {})))

    def test_bad_addresses(self):
        for url in ("http://u:p@proxy:8080", "http://[bad", "http://proxy:port", "ftp://proxy"):
            with self.assertRaises(LayoutError, msg=url):
                settings.resolve({**TRAEFIK, "url": url}, {})


class CheckTests(unittest.TestCase):
    def test_reports_the_result_without_saving(self):
        source = FakeSource([Card("a", "A", "https://a")])
        source.skipped = [("wild@file", "no host")]
        svc, _ = make_service(source, settings=None)
        self.assertEqual(svc.check_settings(TRAEFIK), {"sites": 1, "skipped": [{"name": "wild@file", "reason": "no host"}]})
        self.assertFalse(svc.state()["configured"])

    def test_reports_the_error(self):
        svc, _ = make_service(FakeSource(error="connection failed"))
        self.assertEqual(svc.check_settings({**CONFIGURED, "api_secret": ""}), {"error": "connection failed"})
        with self.assertRaises(LayoutError):                       # the stored secret is not sent to a new address
            svc.check_settings({"url": "https://evil", "api_key": "k"})


class CheckUrlTests(unittest.TestCase):
    def test_checks_and_icons_go_through_the_proxy_when_asked(self):
        seen = []
        cards = [Card("a", "A", "https://a", "10.0.0.1:80"), Card("b", "B", "https://b", "box:80", check_url="https://b")]
        svc, _ = make_service(FakeSource(cards), probe=lambda t: seen.append(t) or {"up": True},
                              fetch_icon=lambda t: seen.append(t))
        svc.state()
        svc.health()
        svc.icon("a")
        svc.icon("b")
        self.assertEqual(sorted(seen), ["10.0.0.1:80"] * 2 + ["https://b"] * 2)


if __name__ == "__main__":
    unittest.main()
