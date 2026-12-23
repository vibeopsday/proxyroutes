import io
import unittest

from proxyroutes.adapters.icons import MAX_LINKS, IconFetcher, icon_links, sniff

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


class LinkTests(unittest.TestCase):
    def test_priority_and_forms(self):
        html = ('<html><head><link rel="apple-touch-icon" href="/touch.png">'
                '<link rel="shortcut icon" href="fav.ico"><link rel="stylesheet" href="x.css">'
                '<link rel="icon" href="https://cdn.example/other.png"></head>')
        self.assertEqual(icon_links(html), ["fav.ico", "https://cdn.example/other.png", "/touch.png"])

    def test_broken_html_and_no_links(self):
        self.assertEqual(icon_links("<html><head><link rel=icon href=/a.png"), [])
        self.assertEqual(icon_links("nimic"), [])


class Backend:
    """Every page declares 50 icons that do not exist; each request takes `cost` seconds of the fake clock."""
    def __init__(self, cost):
        self.cost, self.now, self.urls, self.timeouts = cost, 0.0, [], []

    def open(self, req, timeout=None):
        self.urls.append(req.full_url)
        self.timeouts.append(timeout)
        self.now += self.cost
        root = req.full_url.count("/") == 3 and req.full_url.endswith("/")
        return io.BytesIO(b'<link rel="icon" href="/x.png">' * 50 if root else b"not an image")


# Regression: a page with many dead icon links kept the server busy for minutes.
class LimitTests(unittest.TestCase):
    def test_number_of_links_is_limited(self):
        backend = Backend(cost=0)
        self.assertIsNone(IconFetcher(2, backend, lambda: backend.now).fetch("10.0.0.1:80"))
        self.assertEqual(len(backend.urls), 2 * (1 + MAX_LINKS + 1))      # http and https: page, links, /favicon.ico

    def test_total_time_is_limited(self):
        backend = Backend(cost=1.5)
        self.assertIsNone(IconFetcher(2, backend, lambda: backend.now).fetch("10.0.0.1:80"))
        self.assertLess(backend.now, 8 + 2)                               # 4 x timeout, plus at most the last request
        self.assertLessEqual(max(backend.timeouts), 2)
        self.assertLessEqual(backend.timeouts[-1], 0.5)                   # only what is left of the total

    def test_trickling_answer_is_cut(self):
        class Trickle(Backend):
            def open(self, req, timeout=None):
                outer = self
                class Response(io.BytesIO):
                    def read1(self, size=-1):
                        outer.now += 1
                        return b"x"
                return Response()
        backend = Trickle(cost=0)
        self.assertIsNone(IconFetcher(2, backend, lambda: backend.now).fetch("10.0.0.1:80"))
        self.assertLessEqual(backend.now, 9)


class SniffTests(unittest.TestCase):
    def test_types(self):
        self.assertEqual(sniff(PNG), "image/png")
        self.assertEqual(sniff(b"\x00\x00\x01\x00abc"), "image/x-icon")
        self.assertEqual(sniff(b"GIF89a.."), "image/gif")
        self.assertEqual(sniff(b'<?xml version="1.0"?><svg xmlns="x"/>'), "image/svg+xml")
        self.assertEqual(sniff(b"RIFF\x00\x00\x00\x00WEBPVP8 "), "image/webp")
        self.assertIsNone(sniff(b"<html><body>Login</body></html>"))
        self.assertIsNone(sniff(b""))


class StaysOnBackendTests(unittest.TestCase):
    # Regression: a path starting with // was read as another server.
    def test_a_link_or_redirect_never_changes_the_server(self):
        from urllib.parse import urljoin, urlsplit
        for base in ("http://10.0.0.5:3000/", "https://photos.example.lan/"):
            for link in ("http://x//evil.example/a", "////evil.example/a", "//x//evil.example/a?q=1", "http://x///evil.example",
                         "http://x/\\\\evil.example/a", "//evil.example/a", "http://u:p@evil.example/a", "http://x//evil.example:80/"):
                url = IconFetcher._on_backend(base, urljoin(base, link))
                self.assertEqual(urlsplit(url)[:2], urlsplit(base)[:2], (link, url))
        self.assertEqual(IconFetcher._on_backend("http://b:1/", "https://pub.example/a/i.png?v=2"), "http://b:1/a/i.png?v=2")
        self.assertIsNone(IconFetcher._on_backend("http://b:1/", "data:image/png;base64,x"))


if __name__ == "__main__":
    unittest.main()
