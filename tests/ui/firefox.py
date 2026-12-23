"""Drives a headless Firefox through Marionette, its built-in remote control. Standard library only."""
import base64
import json
import socket
import subprocess
import time

START_SECONDS = 30


class Firefox:
    def __init__(self, profile, port):
        prefs = {"marionette.port": port, "browser.shell.checkDefaultBrowser": False, "app.update.enabled": False,
                 "datareporting.policy.dataSubmissionEnabled": False, "network.captive-portal-service.enabled": False,
                 "network.connectivity-service.enabled": False, "browser.safebrowsing.update.enabled": False,
                 "services.settings.server": "data:,", "ui.prefersReducedMotion": 1}
        (profile / "user.js").write_text("".join(f"user_pref({json.dumps(k)}, {json.dumps(v)});\n" for k, v in prefs.items()))
        self._process = subprocess.Popen(["firefox", "--headless", "--no-remote", "--marionette", "--profile", str(profile)],
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self._id = 0
        try:
            self._socket = self._connect(port)
            self._reader = self._socket.makefile("rb")
            self._receive()   # greeting
            self.command("WebDriver:NewSession")
        except BaseException:
            self.close()
            raise

    def _connect(self, port):
        end = time.monotonic() + START_SECONDS
        while True:
            try:
                return socket.create_connection(("127.0.0.1", port), timeout=30)
            except OSError:
                if time.monotonic() > end or self._process.poll() is not None:
                    raise RuntimeError("Firefox did not start")
                time.sleep(0.1)

    def _receive(self):
        size = b""
        while (char := self._reader.read(1)) != b":":
            if not char:
                raise RuntimeError("Firefox closed the connection")
            size += char
        return json.loads(self._reader.read(int(size)))

    def command(self, name, **args):
        self._id += 1
        message = json.dumps([0, self._id, name, args]).encode()
        self._socket.sendall(str(len(message)).encode() + b":" + message)
        _, _, error, result = self._receive()
        if error:
            raise RuntimeError(f"{error['error']}: {error['message']}")
        return result

    def run(self, script, *args):
        """Run the body of an async function in the page and return its result."""
        body = f"const done = arguments[arguments.length - 1]; (async (...args) => {{ {script} }})(...arguments)" \
               ".then((v) => done({v}), (e) => done({e: String(e)}));"
        result = self.command("WebDriver:ExecuteAsyncScript", script=body, args=list(args), sandbox=None)["value"]
        if "e" in result:
            raise RuntimeError(result["e"])
        return result.get("v")

    def screenshot(self, path):
        path.write_bytes(base64.b64decode(self.command("WebDriver:TakeScreenshot", full=False)["value"]))

    def close(self):
        self._process.terminate()
        try:
            self._process.wait(10)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()
