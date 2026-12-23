"""IconFetcher against a local backend on an ephemeral port."""
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from proxyroutes.adapters.icons import IconFetcher

PNG = b"\x89PNG\r\n\x1a\n" + b"1" * 30
ICO = b"\x00\x00\x01\x00" + b"2" * 30


def make_handler(routes, redirects=None):
    redirects = redirects or {}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path in redirects:
                self.send_response(302)
                self.send_header("Location", redirects[self.path])
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            hit = routes.get(self.path)
            if hit is None:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body, ctype = hit
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    return H


class IconFetcherTests(unittest.TestCase):
    def serve(self, routes):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(routes))
        threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close()))
        return f"127.0.0.1:{srv.server_address[1]}"

    def test_site_address_instead_of_a_server(self):
        target = self.serve({"/app": (b'<link rel="icon" href="logo.png">', "text/html"), "/logo.png": (PNG, "image/png")})
        self.assertEqual(IconFetcher(2).fetch(f"http://{target}/app"), ("image/png", PNG))

    def test_declared_icon_wins(self):
        target = self.serve({"/": (b'<link rel="icon" href="/static/logo.png">', "text/html"),
                             "/static/logo.png": (PNG, "image/png"), "/favicon.ico": (ICO, "image/x-icon")})
        self.assertEqual(IconFetcher(2).fetch(target), ("image/png", PNG))

    def test_falls_back_to_favicon_ico(self):
        target = self.serve({"/": (b"<html>fara link</html>", "text/html"), "/favicon.ico": (ICO, "image/x-icon")})
        self.assertEqual(IconFetcher(2).fetch(target), ("image/x-icon", ICO))

    def test_non_images_are_ignored(self):
        target = self.serve({"/": (b'<link rel="icon" href="/x.png">', "text/html"),
                             "/x.png": (b"<html>login</html>", "image/png"),
                             "/favicon.ico": (b"<html>login</html>", "image/x-icon")})
        self.assertIsNone(IconFetcher(2).fetch(target))

    def test_public_host_in_links_and_redirects_is_mapped_to_backend(self):
        # the app redirects to the public address and puts the public address in its links
        routes = {"/login": (b'<link rel="icon" href="https://public.invalid/static/icon.png">', "text/html"),
                  "/static/icon.png": (PNG, "image/png")}
        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(routes, redirects={"/": "https://public.invalid/login"}))
        threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close()))
        target = f"127.0.0.1:{srv.server_address[1]}"
        self.assertEqual(IconFetcher(2).fetch(target), ("image/png", PNG))

    def test_favicon_ico_used_when_root_page_fails(self):
        target = self.serve({"/favicon.ico": (ICO, "image/x-icon")})   # "/" gives 404
        self.assertEqual(IconFetcher(2).fetch(target), ("image/x-icon", ICO))

    def test_http_error_on_plain_http_does_not_block_https(self):
        # simulates an HTTPS backend: plain http answers 400, the icon exists only over https
        calls = []

        class Opener:
            def open(self, req, timeout=None):
                calls.append(req.full_url)
                import io, urllib.error
                if req.full_url.startswith("http://"):
                    raise urllib.error.HTTPError(req.full_url, 400, "plain http", {}, io.BytesIO(b""))
                body = PNG if req.full_url.endswith("favicon.ico") else b"<html></html>"

                class R(io.BytesIO):
                    def __enter__(self): return self
                    def __exit__(self, *a): self.close()
                return R(body)

        self.assertEqual(IconFetcher(2, Opener()).fetch("10.0.0.9:8006"), ("image/png", PNG))
        self.assertTrue(any(u.startswith("https://") for u in calls))

    def test_redirect_loop_gives_up(self):
        routes = {}
        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(routes, redirects={"/": "/", "/favicon.ico": "/favicon.ico"}))
        threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close()))
        self.assertIsNone(IconFetcher(2).fetch(f"127.0.0.1:{srv.server_address[1]}"))

    def test_too_large_is_rejected(self):
        target = self.serve({"/": (b"", "text/html"), "/favicon.ico": (PNG + b"0" * 300_000, "image/png")})
        self.assertIsNone(IconFetcher(2).fetch(target))

    def test_closed_port_and_garbage_targets(self):
        self.assertIsNone(IconFetcher(1).fetch("127.0.0.1:1"))
        self.assertIsNone(IconFetcher(1).fetch("host with space:80"))


if __name__ == "__main__":
    unittest.main()
