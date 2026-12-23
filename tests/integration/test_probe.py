"""probe() against a local TCP port on an ephemeral port."""
import socket
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from proxyroutes.adapters.probe import probe, split_target


class SplitTests(unittest.TestCase):
    def test_forms(self):
        self.assertEqual(split_target("10.0.0.5:3000"), ("10.0.0.5", 3000))
        self.assertEqual(split_target("backend"), ("backend", 80))
        self.assertEqual(split_target("[::1]:8080"), ("::1", 8080))
        self.assertEqual(split_target("[::1]"), ("::1", 80))
        self.assertEqual(split_target("fe80::1"), ("fe80::1", 80))


class ProbeTests(unittest.TestCase):
    def test_open_port_is_up_closed_is_down(self):
        with socket.socket() as srv:
            srv.bind(("127.0.0.1", 0))
            srv.listen()
            port = srv.getsockname()[1]
            self.assertEqual(probe(f"127.0.0.1:{port}", 2), {"up": True})
        self.assertEqual(probe(f"127.0.0.1:{port}", 1), {"up": False})   # closed after leaving the with block

    def test_invalid_targets_are_down(self):
        for bad in ("", "host with space:80", "127.0.0.1:99999", "127.0.0.1:abc", "does-not-exist.invalid:80"):
            self.assertEqual(probe(bad, 1), {"up": False}, bad)


class ProbeUrlTests(unittest.TestCase):
    def test_gateway_errors_are_down_any_other_answer_is_up(self):
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self.send_response(int(self.path[1:]))
                self.end_headers()

        srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}/"
        try:
            for code in (200, 302, 401, 404, 500):
                self.assertEqual(probe(f"{base}{code}", 2), {"up": True}, code)
            for code in (502, 503, 504):
                self.assertEqual(probe(f"{base}{code}", 2), {"up": False}, code)
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertEqual(probe(base, 1), {"up": False})           # nobody listens any more

    def test_unknown_name_is_not_reported_as_down(self):
        with mock.patch("socket.getaddrinfo", side_effect=socket.gaierror(-2, "Name or service not known")):
            self.assertEqual(probe("http://photos.example.lan", 1), {"up": None})


if __name__ == "__main__":
    unittest.main()
