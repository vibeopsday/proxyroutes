import threading
import unittest

from proxyroutes.core import layout as lay
from proxyroutes.core.layout import Card
from proxyroutes.core.service import Service, SourceError


class MemStore:
    def __init__(self, data=None):
        self.data = data

    def load(self):
        return self.data

    def save(self, data):
        self.data = data


class FakeSource:
    skipped = ()

    def __init__(self, cards=None, error=None):
        self.cards, self.error, self.calls = cards or [], error, 0

    def fetch(self):
        self.calls += 1
        if self.error:
            raise SourceError(self.error)
        return self.cards


CONFIGURED = {"url": "https://fw", "api_key": "k", "api_secret": "s", "verify_tls": True}


def make_service(source, settings=CONFIGURED, layout=None, cache=10, now=None, probe=None, fetch_icon=None):
    now = now or [0.0]
    svc = Service(MemStore(dict(settings) if settings else None), MemStore(layout),
                  lambda s: source, lambda: now[0], cache, probe, fetch_icon)
    return svc, now


class MergeTests(unittest.TestCase):
    def test_new_cards_appended_ungrouped(self):
        items = lay.merge([Card("a", "A", "https://a"), Card("b", "B", "https://b")], lay.empty_layout())
        self.assertEqual([i["id"] for i in items], ["a", "b"])
        self.assertTrue(all(i["group"] is None and i["available"] for i in items))

    def test_layout_order_group_and_hidden_kept(self):
        layout = {"version": 1, "groups": [{"id": "g", "name": "G"}], "items": [
            {"id": "b", "group": "g", "hidden": True, "title": "X", "label": "B", "url": "https://b"},
            {"id": "a", "group": None, "hidden": False, "title": "", "label": "A", "url": "https://a"}]}
        items = lay.merge([Card("a", "A2", "https://a"), Card("b", "B", "https://b")], layout)
        self.assertEqual([i["id"] for i in items], ["b", "a"])
        self.assertTrue(items[0]["hidden"])
        self.assertEqual(items[0]["custom_title"], "X")
        self.assertEqual(items[1]["label"], "A2")

    def test_missing_card_marked_unavailable_with_snapshot(self):
        layout = {"version": 1, "groups": [], "items": [
            {"id": "gone", "group": None, "hidden": False, "title": "", "label": "Vechi", "url": "https://old"}]}
        (item,) = lay.merge([], layout)
        self.assertFalse(item["available"])
        self.assertEqual(item["label"], "Vechi")


    # The same site has another id in Caddy than in Traefik; the address is the same.
    def test_same_address_with_new_id_keeps_its_place(self):
        layout = lay.normalize({"groups": [{"id": "g", "name": "G"}], "items": [
            {"id": "old-b", "group": "g", "hidden": True, "title": "X", "icon": "🚀", "link": "https://l", "url": "https://b"},
            {"id": "old-a", "url": "https://a"}, {"id": "gone", "url": "https://gone"}]})
        items = lay.merge([Card("new-a", "A", "https://a", "h:1"), Card("new-b", "B", "https://b", "h:2"),
                           Card("new-c", "C", "https://c", "h:3")], layout)
        self.assertEqual([(i["id"], i["available"]) for i in items],
                         [("new-b", True), ("new-a", True), ("gone", False), ("new-c", True)])
        b = items[0]
        self.assertEqual((b["group"], b["hidden"], b["custom_title"], b["icon"], b["custom_link"], b["upstream"]),
                         ("g", True, "X", "🚀", "https://l", "h:2"))

    def test_address_match_never_duplicates_a_card(self):
        layout = lay.normalize({"items": [{"id": "old1", "url": "https://a"}, {"id": "old2", "url": "https://a"},
                                          {"id": "old3", "url": "https://b"}, {"id": "b", "url": "https://b"}]})
        items = lay.merge([Card("a", "A", "https://a"), Card("b", "B", "https://b")], layout)
        self.assertEqual([(i["id"], i["available"]) for i in items],
                         [("a", True), ("old2", False), ("old3", False), ("b", True)])


class NormalizeTests(unittest.TestCase):
    # Regression: values that came from OPNsense must not block saving.
    def test_long_label_and_url_do_not_block_saving(self):
        url = "https://" + "a" * 253
        (item,) = lay.normalize({"items": [{"id": "a", "label": "x" * 500, "url": url}]})["items"]
        self.assertEqual((len(item["label"]), item["url"]), (lay.MAX_TEXT, url))

    def test_columns_clamped_and_group_column_follows(self):
        out = lay.normalize({"columns": 9, "groups": [{"id": "a", "column": 7}, {"id": "b", "column": -3}]})
        self.assertEqual(out["columns"], 4)
        self.assertEqual([g["column"] for g in out["groups"]], [3, 0])
        # Regression: fewer columns must not move the cards for good.
        out = lay.normalize({"columns": 2, "groups": [{"id": "a", "column": 3}]})
        self.assertEqual(out["groups"][0]["column"], 3)
        self.assertEqual(lay.normalize({})["columns"], 1)
        out = lay.normalize({"columns": 2, "items": [{"id": "a", "column": 5}, {"id": "b", "column": 1}, {"id": "c"}]})
        self.assertEqual([i["column"] for i in out["items"]], [3, 1, 0])
        with self.assertRaises(lay.LayoutError):
            lay.normalize({"columns": "x"})

    def test_unknown_group_becomes_none(self):
        out = lay.normalize({"groups": [], "items": [{"id": "a", "group": "zzz", "url": "https://a"}]})
        self.assertIsNone(out["items"][0]["group"])

    def test_rejects_bad_url_scheme(self):
        with self.assertRaises(lay.LayoutError):
            lay.normalize({"items": [{"id": "a", "url": "javascript:alert(1)"}]})

    def test_rejects_duplicates_and_non_dict(self):
        with self.assertRaises(lay.LayoutError):
            lay.normalize({"items": [{"id": "a"}, {"id": "a"}]})
        with self.assertRaises(lay.LayoutError):
            lay.normalize([])


class SlowSource:
    """fetch() blocks until the test lets it go; each call returns the next result."""
    def __init__(self, *results):
        self.results, self.calls = list(results), 0
        self.started, self.go = threading.Semaphore(0), threading.Semaphore(0)

    def fetch(self):
        self.calls += 1
        result = self.results.pop(0)
        self.started.release()
        if not self.go.acquire(timeout=10):
            raise AssertionError("the test did not release the source")
        return result


def in_thread(fn):
    out = []
    t = threading.Thread(target=lambda: out.append(fn()), daemon=True)
    t.start()
    def result():
        t.join(10)
        return out[0]
    return result


class SlowOpnsenseTests(unittest.TestCase):
    A, B = Card("a", "A", "https://a"), Card("b", "B", "https://b")

    def ids(self, state):
        return [i["id"] for i in state["items"]]

    # Regression: one slow call to OPNsense froze every tab.
    def test_other_tabs_get_the_last_data_during_a_slow_fetch(self):
        src = SlowSource([self.A], [self.B])
        svc, now = make_service(src)
        src.go.release()
        svc.state()
        now[0] = 11
        slow = in_thread(svc.state)
        self.assertTrue(src.started.acquire(timeout=10) and src.started.acquire(timeout=10))
        other = in_thread(svc.state)
        self.assertEqual(self.ids(other()), ["a"])        # answered while the fetch is still running
        self.assertEqual(svc.health(), {})
        src.go.release()
        self.assertEqual(self.ids(slow()), ["b"])
        self.assertEqual(src.calls, 2)

    def test_first_load_is_one_fetch_shared_by_all_tabs(self):
        src = SlowSource([self.A])
        svc, _ = make_service(src)
        tabs = [in_thread(svc.state) for _ in range(3)]
        self.assertTrue(src.started.acquire(timeout=10))
        src.go.release()
        self.assertEqual([self.ids(t()) for t in tabs], [["a"]] * 3)
        self.assertEqual(src.calls, 1)

    def test_fetch_started_before_a_settings_change_is_discarded(self):
        src = SlowSource([self.A], [self.B])
        svc, _ = make_service(src)
        tab = in_thread(svc.state)
        self.assertTrue(src.started.acquire(timeout=10))
        svc.save_settings({"url": "https://fw", "api_key": "k", "source": "traefik"})   # must not wait for the fetch
        src.go.release()
        src.go.release()
        self.assertEqual(self.ids(tab()), ["b"])
        self.assertEqual(self.ids(svc.state()), ["b"])


class HealthTests(unittest.TestCase):
    def test_probes_only_discovered_cards_and_caches(self):
        calls = []
        def probe(url):
            calls.append(url)
            return {"up": True}
        svc, now = make_service(FakeSource([Card("a", "A", "https://a", "10.0.0.1:80"), Card("b", "B", "https://b", "10.0.0.2:81")]), probe=probe)
        svc.state()
        self.assertEqual(sorted(svc.health()), ["a", "b"])
        svc.health()
        self.assertEqual(len(calls), 2)          # the second call comes from the cache
        now[0] = 11
        svc.health()
        self.assertEqual(len(calls), 4)
        self.assertEqual(sorted(set(calls)), ["10.0.0.1:80", "10.0.0.2:81"])   # the destination is checked, not the public URL

    def test_disabled_without_probe_or_not_configured(self):
        svc, _ = make_service(FakeSource([Card("a", "A", "https://a")]))
        svc.state()
        self.assertEqual(svc.health(), {})
        svc, _ = make_service(FakeSource(), settings=None, probe=lambda u: {})
        self.assertEqual(svc.health(), {})


class IconCacheTests(unittest.TestCase):
    def test_cache_hit_miss_ttl_and_unknown_ids(self):
        calls = []
        def fetch(target):
            calls.append(target)
            return ("image/png", b"x") if target == "10.0.0.1:80" else None
        svc, now = make_service(FakeSource([Card("a", "A", "https://a", "10.0.0.1:80"),
                                            Card("b", "B", "https://b", "10.0.0.2:80")]), fetch_icon=fetch)
        self.assertIsNone(svc.icon("a"))               # the cards have not been read yet
        svc.state()
        self.assertEqual(svc.icon("a"), ("image/png", b"x"))
        svc.icon("a")
        self.assertEqual(calls, ["10.0.0.1:80"])      # second call: from the cache
        self.assertIsNone(svc.icon("b"))
        svc.icon("b")
        self.assertEqual(calls.count("10.0.0.2:80"), 1)
        now[0] = 301                                   # a missing icon is retried sooner
        svc.icon("b")
        self.assertEqual(calls.count("10.0.0.2:80"), 2)
        self.assertEqual(calls.count("10.0.0.1:80"), 1)
        self.assertIsNone(svc.icon("unknown"))

    def test_disabled_without_fetcher(self):
        svc, _ = make_service(FakeSource([Card("a", "A", "https://a", "10.0.0.1:80")]))
        svc.state()
        self.assertIsNone(svc.icon("a"))


class LinkOverrideTests(unittest.TestCase):
    def test_link_validated_kept_and_merged(self):
        out = lay.normalize({"items": [{"id": "a", "link": " https://nas.local:5000/app "}, {"id": "b"}]})
        self.assertEqual(out["items"][0]["link"], "https://nas.local:5000/app")
        self.assertEqual(out["items"][1]["link"], "")
        items = lay.merge([Card("a", "A", "https://a", "10.0.0.1:80"), Card("c", "C", "https://c")], out)
        self.assertEqual(items[0]["custom_link"], "https://nas.local:5000/app")
        self.assertEqual(items[0]["url"], "https://a")           # the generated address is untouched
        self.assertEqual(items[2]["custom_link"], "")            # a new card has no override

    def test_unsafe_links_rejected(self):
        for bad in ("javascript:alert(1)", "data:text/html,x", "ftp://x", "https://a b", "x" * 2001, 5):
            with self.assertRaises(lay.LayoutError, msg=str(bad)[:20]):
                lay.normalize({"items": [{"id": "a", "link": bad}]})


class IconTests(unittest.TestCase):
    def test_icon_kept_and_truncated(self):
        out = lay.normalize({"items": [{"id": "a", "icon": "🚀", "url": "https://a"},
                                       {"id": "b", "icon": "x" * 50}]})
        self.assertEqual(out["items"][0]["icon"], "🚀")
        self.assertEqual(len(out["items"][1]["icon"]), 8)
        (item,) = lay.merge([Card("a", "A", "https://a")], out | {"items": out["items"][:1]})
        self.assertEqual(item["icon"], "🚀")


class ServiceTests(unittest.TestCase):
    def test_not_configured_does_not_fetch(self):
        src = FakeSource([Card("a", "A", "https://a")])
        svc, _ = make_service(src, settings=None)
        state = svc.state()
        self.assertFalse(state["configured"])
        self.assertEqual(src.calls, 0)

    def test_cache_and_force(self):
        src = FakeSource([Card("a", "A", "https://a")])
        svc, now = make_service(src)
        svc.state(); svc.state()
        self.assertEqual(src.calls, 1)
        now[0] = 11
        svc.state()
        self.assertEqual(src.calls, 2)
        svc.state(force=True)
        self.assertEqual(src.calls, 3)

    def test_error_keeps_last_good_cards_and_marks_stale(self):
        src = FakeSource([Card("a", "A", "https://a")])
        svc, now = make_service(src)
        svc.state()
        src.error = "connection failed"
        now[0] = 50
        state = svc.state()
        self.assertTrue(state["stale"])
        self.assertEqual(state["error"], "connection failed")
        self.assertEqual(len(state["items"]), 1)

    def test_secret_never_returned_and_kept_when_blank(self):
        svc, _ = make_service(FakeSource())
        self.assertNotIn("api_secret", svc.get_settings())
        self.assertTrue(svc.get_settings()["secret_set"])
        svc.save_settings({"url": "https://fw/", "api_key": "k2", "api_secret": "", "verify_tls": True})
        stored = svc._settings_store.load()
        self.assertEqual(stored["api_secret"], "s")
        self.assertEqual(stored["url"], "https://fw")
        self.assertEqual(stored["api_key"], "k2")

    # Security: turning TLS verification off would let the kept secret be intercepted.
    def test_secret_required_when_tls_verification_is_turned_off(self):
        svc, _ = make_service(FakeSource())
        with self.assertRaises(lay.LayoutError):
            svc.save_settings({"url": "https://fw", "api_key": "k", "api_secret": "", "verify_tls": False})
        self.assertTrue(svc._settings_store.load()["verify_tls"])

    # Regression: the stored secret must not follow a new URL.
    def test_secret_required_when_url_changes(self):
        svc, _ = make_service(FakeSource())
        with self.assertRaises(lay.LayoutError):
            svc.save_settings({"url": "https://fw2", "api_key": "k", "api_secret": "", "verify_tls": True})
        self.assertEqual(svc._settings_store.load()["url"], "https://fw")
        svc.save_settings({"url": "https://fw2", "api_key": "k", "api_secret": "new", "verify_tls": True})
        self.assertEqual(svc._settings_store.load()["api_secret"], "new")

    # Regression: lights and icons of the old connection must not survive.
    def test_saving_settings_resets_health_and_icons(self):
        calls = []
        svc, _ = make_service(FakeSource([Card("a", "A", "https://a", "h:1")]),
                              probe=lambda t: calls.append("probe") or {"up": True},
                              fetch_icon=lambda t: calls.append("icon"))
        for _ in range(2):
            svc.state(); svc.health(); svc.icon("a")
            svc.save_settings({"url": "https://fw", "api_key": "k", "verify_tls": True})
        self.assertEqual(calls, ["probe", "icon"] * 2)

    # Regression: two devices silently overwrote each other's layout.
    def test_layout_saved_from_an_old_revision_is_refused(self):
        layout = {"version": 1, "groups": [], "items": []}          # saved before revisions existed
        svc, _ = make_service(FakeSource(), layout=layout)
        self.assertEqual(svc.state()["rev"], 0)
        self.assertEqual(svc.save_layout({"rev": 0, "groups": [{"id": "phone"}]}), 1)
        for stale in ({"rev": 0}, {}, {"rev": None}, {"rev": 2}):
            with self.assertRaises(lay.LayoutConflict):
                svc.save_layout({**stale, "groups": [{"id": "pc"}]})
        self.assertEqual([g["id"] for g in svc.state()["groups"]], ["phone"])
        self.assertEqual(svc.save_layout({"rev": svc.state()["rev"], "groups": []}), 2)

    def test_source_defaults_to_caddy_and_can_be_switched(self):
        svc, _ = make_service(FakeSource())                     # settings saved before the choice existed
        self.assertEqual(svc.get_settings()["source"], "caddy")
        same = {"url": "https://fw", "api_key": "k", "verify_tls": True}
        svc.save_settings({**same, "source": "traefik"})        # same address: the secret is not needed again
        self.assertEqual(svc.get_settings()["source"], "traefik")
        svc.save_settings(same)                                 # a client that does not send it changes nothing
        self.assertEqual(svc.get_settings()["source"], "traefik")
        for bad in ("nginx", "", None, ["caddy"]):
            with self.assertRaises(lay.LayoutError):
                svc.save_settings({**same, "source": bad})

    def test_rejects_bad_settings_url(self):
        svc, _ = make_service(FakeSource())
        for bad in ("ftp://x", "https://fw.example lan", "https://", "fw.example.lan"):
            with self.assertRaises(lay.LayoutError, msg=bad):
                svc.save_settings({"url": bad})


if __name__ == "__main__":
    unittest.main()
