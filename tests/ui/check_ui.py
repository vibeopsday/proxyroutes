"""The page in a real Firefox, on eight screen sizes. Needs Firefox on the host; run with `scripts/test.sh ui`.

Not part of the default test run, because the machine that builds a release may have no browser.
UI_SCREENSHOTS=1 also saves what each screen looked like to dist/ui/.
"""
import os
import shutil
import socket
import tempfile
import threading
import unittest
from pathlib import Path

from proxyroutes.adapters.storage import JsonFileStore
from proxyroutes.core.auth import Auth
from proxyroutes.core.layout import Card
from proxyroutes.core.service import Service
from proxyroutes.web.server import create_server
from tests.ui.firefox import Firefox

ROOT = Path(__file__).resolve().parents[2]
SCREENS = {"small phone": (360, 640), "phone": (390, 844), "tablet": (768, 1024), "tablet on its side": (1024, 768),
           "small laptop": (1280, 720), "laptop": (1366, 768), "full HD": (1920, 1080), "large monitor": (2560, 1440)}
NAMES = ["photos", "media", "music", "git", "wiki", "files", "notes", "ci", "home", "status", "metrics", "vault",
         "a-service-with-a-really-long-name", "printer"]
SETTINGS = {"source": "traefik_api", "url": "http://192.0.2.1:8080", "api_key": "", "api_secret": "", "verify_tls": True}


class FakeSource:
    skipped = []

    def fetch(self):
        return [Card(n, n, f"https://{n}.example.lan", f"192.168.10.{i + 10}:8080") for i, n in enumerate(NAMES)]


def layout():
    def item(n, i):
        return {"id": n, "group": [None, "g1", "g2", "g3"][i % 4], "column": 0, "hidden": n == "printer", "title": "", "icon": "",
                "link": "", "label": n, "url": f"https://{n}.example.lan"}
    groups = [{"id": f"g{i + 1}", "name": name, "column": i} for i, name in enumerate(["Media", "Work", "Home"])]
    return {"columns": 3, "groups": groups, "items": [item(n, i) for i, n in enumerate([*NAMES, "gone"])]}


@unittest.skipUnless(shutil.which("firefox"), "Firefox is not installed")
class UiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # not in a hidden folder: a packaged Firefox may not read those
        (ROOT / "dist").mkdir(exist_ok=True)
        cls.tmp = tempfile.TemporaryDirectory(dir=ROOT / "dist", prefix="ui-run-", ignore_cleanup_errors=True)
        cls.addClassCleanup(cls.tmp.cleanup)
        tmp = Path(cls.tmp.name)
        cls.stores = JsonFileStore(tmp / "settings.json", 0o600), JsonFileStore(tmp / "layout.json")
        cls.service = Service(*cls.stores, lambda s: FakeSource(), lambda: 0.0, 60,
                              probe=lambda target: {"up": not target.startswith("192.168.10.17")})
        auth = Auth(JsonFileStore(tmp / "auth.json", 0o600, keep_corrupt=True), lambda: 1000.0)
        server = create_server("127.0.0.1", 0, cls.service, auth, 3600, set(), "1.2.3")
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(server.shutdown)
        profile = tmp / "profile"
        profile.mkdir()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        cls.firefox = Firefox(profile, port)
        cls.addClassCleanup(cls.firefox.close)
        cls.firefox.command("WebDriver:SetWindowRect", width=2600, height=1600)
        cls.firefox.command("WebDriver:Navigate", url=f"http://127.0.0.1:{server.server_address[1]}/healthz")
        cls.firefox.run((Path(__file__).parent / "page.js").read_text())

    def setUp(self):
        self.service.save_settings(SETTINGS)
        self.stores[1].save({**layout(), "version": 1, "rev": 1})

    def js(self, script, *args):
        return self.firefox.run(script, *args)

    def expect(self, actual, wanted, what):
        with self.subTest(what):   # goes on after a failure: one run lists everything
            self.assertEqual(actual, wanted)

    def on_every_screen(self, check, theme="dark"):
        for name, (width, height) in SCREENS.items():
            with self.subTest(screen=name, size=f"{width}x{height}"):
                self.js("await ui.open(...args)", width, height, theme)
                check(name)
                self.expect(self.js("return ui.errors"), [], "JavaScript errors")

    def look(self, screen, state):
        if os.environ.get("UI_SCREENSHOTS"):
            folder = ROOT / "dist" / "ui"
            folder.mkdir(exist_ok=True)
            self.firefox.screenshot(folder / f"{state}-{screen.replace(' ', '-')}.png")
        self.expect(self.js("return ui.audit()"), [], state)

    def test_cards(self):
        def check(screen):
            self.look(screen, "cards")
            self.expect(self.js("return ui.pillCovers()"), [], "cards under the status")
        self.on_every_screen(check)

    def test_links_do_not_tell_where_they_were_opened_from(self):
        """Some services refuse a visit that names another site; a proxy may replace the Referrer-Policy header of the page."""
        self.js("await ui.open(1280, 720, 'dark')")
        rels = self.js("return [...ui.doc.querySelectorAll('a.card')].map((n) => n.rel)")
        self.assertTrue(rels)
        self.assertEqual(set(rels), {"noopener noreferrer"})

    def test_first_start(self):
        self.stores[0].save({})
        self.on_every_screen(lambda screen: self.look(screen, "first-start"))

    def saved(self):
        return self.stores[1].load()

    def edit(self, width=1280, height=720):
        self.js("await ui.open(args[0], args[1], 'dark'); ui.$('#btn-edit').click()", width, height)

    def test_edit_moves_nothing(self):
        def check(screen):
            before = self.js("return ui.places()")
            self.js("ui.$('#btn-edit').click()")
            self.look(screen, "edit")
            self.expect(self.js("return ui.places()"), before, "everything stays in place")
            self.expect(self.js("return ui.pillCovers()"), [], "cards under the status")
            self.js("ui.$('.chip button').click()")   # without the hidden cards the page ends with a column
            self.expect(self.js("return ui.pillCovers()"), [], "cards under the bar")
            self.js("ui.card('printer').click(); ui.press('Hide card')")
            for name in ("photos", "git", "vault"):
                self.js("ui.card(args[0]).click()", name)
                self.look(screen, "edit-card")
                self.expect(self.js("return ui.places()"), before, "everything stays in place with the panel open")
                self.expect(self.js("return ui.covered(ui.card(args[0]))", name), False, f"the panel covers {name}")
            self.js("ui.press('Preview')")
            self.look(screen, "edit-preview")
            self.expect(self.js("return ui.places()"), before, "everything stays in place in the preview")
            self.js("ui.press('Cancel'); ui.press('Drop changes', '#ask'); await ui.until(() => ui.$('#btn-edit').textContent === 'Edit')")
            self.expect(self.js("return ui.places()"), before, "everything stays in place after Cancel")
        self.on_every_screen(check)

    def test_edit_is_saved_by_done(self):
        self.edit()
        self.js("""ui.card('photos').click(); ui.fill('title', 'Pictures'); ui.fill('icon', '📷'); ui.fill('link', 'https://pictures.example.lan/x');
                   ui.fill('group', 'g2')""")
        self.assertEqual(self.saved()["rev"], 1, "saved before Done")
        self.js("ui.press('Preview')")
        self.assertEqual(self.js("return [ui.card('Pictures').tagName, ui.card('Pictures').href, ui.shown(ui.$('#panel'))]"),
                         ["A", "https://pictures.example.lan/x", False])
        self.assertEqual(self.saved()["rev"], 1, "saved by Preview")
        self.js("ui.press('Back to editing'); ui.press('Done'); await ui.until(() => ui.$('#btn-edit').textContent === 'Edit')")
        item = next(i for i in self.saved()["items"] if i["id"] == "photos")
        self.assertEqual((item["title"], item["icon"], item["link"], item["group"]), ("Pictures", "📷", "https://pictures.example.lan/x", "g2"))
        self.assertEqual(self.js("return ui.errors"), [])

    def test_cancel_drops_the_changes_after_asking(self):
        self.edit()
        before = self.js("return ui.names('#main .title')")
        self.js("ui.card('photos').click(); ui.press('Hide card'); ui.press('Cancel')")
        self.assertEqual(self.js("return ui.audit()"), [])
        self.js("ui.press('Keep editing', '#ask'); await ui.until(() => !ui.$('#ask').open)")
        self.assertNotIn("photos", self.js("return ui.names('#main .title')"))
        self.js("ui.press('Cancel'); ui.press('Drop changes', '#ask'); await ui.until(() => ui.$('#btn-edit').textContent === 'Edit')")
        self.assertEqual(self.js("return ui.names('#main .title')"), before)
        self.assertEqual(self.saved()["rev"], 1)

    def test_another_device_is_not_overwritten_silently(self):
        for answer, title in (("Load the other one", "theirs"), ("Save mine", "mine")):
            with self.subTest(answer):
                self.setUp()
                self.edit()
                other = {**layout(), "version": 1, "rev": 2}
                other["items"][0]["title"] = "theirs"
                self.js("ui.card('photos').click(); ui.fill('title', 'mine')")
                self.stores[1].save(other)
                self.js("ui.press('Done'); await ui.until(() => ui.$('#ask').open)")
                self.assertEqual(self.saved()["items"][0]["title"], "theirs")
                self.js("ui.press(args[0], '#ask'); await ui.until(() => ui.$('#btn-edit').textContent === 'Edit')", answer)
                self.js("await ui.until(() => ui.card(args[0]))", title)
                self.assertEqual(self.saved()["items"][0]["title"], title)

    def test_wrong_address_is_refused(self):
        self.edit()
        self.js("ui.card('photos').click(); ui.fill('link', 'javascript:alert(1)')")
        self.assertEqual(self.js("const i = ui.$('#panel [name=link]'); return [i.validity.valid, i.validationMessage.includes('http')]"), [False, True])

    def test_groups(self):
        self.edit()
        self.js("ui.press('+ Group')")
        self.assertEqual(self.js("return [ui.doc.activeElement.name, ui.doc.activeElement.value]"), ["title", "New group"])
        self.js("ui.fill('title', 'Tools'); ui.fill('column', '2'); ui.press('Up')")
        self.js("ui.$('[data-group=g2] .more').click(); ui.press('Delete group')")
        self.js("ui.press('Delete group', '#ask'); await ui.until(() => !ui.$('#ask').open); await ui.until(() => !ui.$('[data-group=g2]'))")
        self.js("ui.press('Done'); await ui.until(() => ui.$('#btn-edit').textContent === 'Edit')")
        saved = self.saved()
        self.assertEqual([(g["name"], g["column"]) for g in saved["groups"]], [("Media", 0), ("Tools", 2), ("Home", 2)])
        self.assertEqual({(i["group"], i["column"]) for i in saved["items"] if i["id"] in ("music", "notes")}, {(None, 1)})

    def test_order_with_buttons_and_dragging(self):
        media = "return ui.names('[data-group=g1] .title')"
        self.edit()
        self.assertEqual(self.js(media), ["media", "files", "status"])
        self.js("ui.card('media').click(); ui.press('Later')")
        self.assertEqual(self.js(media), ["files", "media", "status"])
        self.js("ui.drag(ui.card('status'), ui.card('files'), .9, .1)")   # upper half: before
        self.assertEqual(self.js(media), ["status", "files", "media"])
        self.js("ui.drag(ui.card('git'), ui.card('files'), .1, .9)")       # lower half: after
        self.assertEqual(self.js(media), ["status", "files", "git", "media"])
        self.js("ui.drag(ui.$('[data-group=g1] .group-toggle'), ui.$('[data-group=g2]'), .5, .1)")
        self.assertEqual(self.js("return [...ui.$('[data-group=g2]').parentNode.querySelectorAll('[data-group]')].map((n) => n.dataset.group)"), ["g1", "g2"])

    def test_hidden_cards(self):
        self.edit()
        self.js("ui.card('a-service-with-a-really-long-name').click(); ui.press('Hide card')")
        sizes = self.js("""return [...ui.doc.querySelectorAll('.chip button')].map((n) => { const r = n.getBoundingClientRect();
                           return [r.width, r.height].map(Math.round).join('x'); })""")
        self.assertEqual((len(sizes), len(set(sizes))), (2, 1), sizes)
        self.js("ui.$('.chip button').click()")
        self.assertEqual(self.js("return ui.doc.querySelectorAll('.chip').length"), 1)

    def test_nothing_is_shown_after_logout(self):
        self.addCleanup((Path(self.tmp.name) / "auth.json").unlink, missing_ok=True)
        self.js("""await ui.open(1280, 720, 'dark'); ui.$('#btn-edit').click(); ui.press('Cancel');
                   await ui.win.api('PUT', '/api/password', { new: 'correct horse' }); await ui.win.load();
                   ui.$('#btn-settings').click(); await ui.until(() => ui.$('#settings').open); ui.$('#tab-page').click();
                   ui.press('Change…'); ui.press('Log out on all devices');
                   await ui.until(() => ui.doc.body.classList.contains('locked'))""")
        self.assertFalse(self.js("return ui.shown(ui.$('#btn-tv'))"))
        self.js("ui.$('#btn-tv').click(); ui.win.setTv(true); ui.win.render(); ui.win.fitTv()")
        self.assertEqual(self.js("return [ui.names('.card, .chip, #summary span'), ui.names('.welcome h2')]"), [[], ["Log in"]])
        self.assertNotIn("photos", self.js("return ui.doc.body.textContent"))
        self.js("ui.$('.auth input').value = 'correct horse'; ui.press('Log in'); await ui.until(() => ui.card('photos'))")
        self.assertEqual(self.js("return ui.errors"), [])

    def test_no_browser_popups(self):
        for script in (ROOT / "app/proxyroutes/web/static").glob("*.js"):
            self.assertNotRegex(script.read_text(), r"\b(alert|confirm|prompt)\(", script.name)

    def test_settings(self):
        def check(screen):
            self.js("ui.$('#btn-settings').click(); await ui.until(() => ui.$('#settings').open)")
            size = self.js("return ui.rect('#settings')")
            self.look(screen, "settings-source")
            self.js("ui.$('#tab-page').click()")
            self.look(screen, "settings-page")
            self.expect(self.js("return ui.rect('#settings')"), size, "the window keeps its size")
        self.on_every_screen(check)

    def test_password_row(self):
        def check(screen):
            self.js("ui.$('#btn-settings').click(); await ui.until(() => ui.$('#settings').open); ui.$('#tab-page').click(); ui.press('Set…')")
            self.look(screen, "settings-password")
            self.expect(self.js("return ui.doc.activeElement.name"), "new", "ready to type")
        self.on_every_screen(check)

    def test_tv(self):
        def check(screen):
            self.js("ui.$('#btn-tv').click(); await ui.until(() => ui.doc.body.classList.contains('tv'))")
            self.look(screen, "tv")
            self.expect(self.js("return ui.names('#summary span')"), ["1 down", "12 up"], "summary")
            self.expect(self.js("return ui.$('.card.bad').parentNode.firstChild === ui.$('.card.bad')"), True, "what is down comes first")
            if SCREENS[screen][0] >= 1024:
                self.expect(self.js("return ui.doc.documentElement.scrollHeight <= ui.win.innerHeight"), True, "fits without scrolling")
            self.js("ui.doc.dispatchEvent(new ui.win.KeyboardEvent('keydown', { key: 'Escape' }))")
            self.expect(self.js("return ui.doc.body.classList.contains('tv')"), False, "Escape leaves")
        self.on_every_screen(check)

    def test_tv_fits_many_cards(self):
        many = layout()
        many["groups"] = [{"id": f"g{i}", "name": f"Group {i}", "column": i % 3} for i in range(1, 9)]
        for i, item in enumerate(many["items"]):
            item["group"] = f"g{i % 8 + 1}"
        self.stores[1].save({**many, "version": 1, "rev": 1})
        self.js("await ui.open(1920, 1080, 'dark'); ui.$('#btn-tv').click()")
        self.assertTrue(self.js("return ui.doc.documentElement.scrollHeight <= ui.win.innerHeight"))

    def test_light_theme(self):
        self.on_every_screen(lambda screen: self.look(screen, "light"), "light")

    def test_a_removed_site_looks_different(self):
        self.js("await ui.open(1280, 720, 'dark')")
        self.assertLess(float(self.js("return ui.win.getComputedStyle(ui.$('.card.unavailable')).opacity")), 1)

    def test_cards_to_drag_show_a_hand(self):
        self.js("await ui.open(1280, 720, 'dark'); ui.$('#btn-edit').click()")
        self.assertEqual(self.js("return ui.win.getComputedStyle(ui.$('.card[draggable]')).cursor"), "grab")

    def test_contrast(self):
        """WCAG AA: 4.5 for text. Checked for every color in both themes."""
        for theme in ("dark", "light"):
            self.js("await ui.open(1280, 720, args[0]); ui.$('#btn-settings').click(); await ui.until(() => ui.$('.swatch'))", theme)
            for accent in self.js("return [...ui.doc.querySelectorAll('.swatch')].map((n) => n.dataset.color)"):
                low = self.js("""
                    ui.doc.documentElement.dataset.accent = args[0];
                    const css = ui.win.getComputedStyle(ui.doc.documentElement), v = (n) => css.getPropertyValue(n);
                    const pairs = { text: [v("--fg"), v("--bg")], muted: [v("--muted"), v("--bg")], warning: [v("--warn"), v("--bg")],
                                    "main button": [v("--on-accent"), v("--accent")], name: [v("--accent"), v("--bg")] };
                    return Object.entries(pairs).map(([k, p]) => [k, ui.contrast(...p)])
                      .filter(([k, c]) => c < (k === "name" ? 3 : 4.5)).map(([k, c]) => `${k} ${c.toFixed(1)}`)""", accent)
                with self.subTest(theme=theme, accent=accent):
                    self.assertEqual(low, [])
