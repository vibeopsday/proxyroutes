"""Orchestration: settings + card source + layout, with a short cache.

Dependencies (storage, source, clock) are injected; this module does no I/O itself.
"""
import threading
from concurrent.futures import ThreadPoolExecutor

from . import layout as lay
from . import settings as settings_rules

MAX_SKIPPED = 100    # sites without a card listed after a connection test


class SourceError(Exception):
    """Error while reading the cards; the message is safe to display (no secrets)."""


class Service:
    def __init__(self, settings_store, layout_store, source_factory, clock, cache_seconds, probe=None, fetch_icon=None):
        self._settings_store = settings_store
        self._layout_store = layout_store
        self._source_factory = source_factory  # settings dict -> object with fetch() -> [Card] and skipped
        self._clock = clock
        self._cache_seconds = cache_seconds
        self._probe = probe  # Card.target -> {up: bool|None}; None = no health checks
        self._fetch_icon = fetch_icon  # Card.target -> (content_type, bytes) | None; None = no icons
        self._icons = {}               # id -> (expires_at, result|None)
        self._icon_locks = {}
        self._layout_lock = threading.Lock()
        self._health_lock = threading.Lock()
        self._health = {}
        self._health_at = None
        self._health_for = None        # settings revision the health results belong to
        self._fetch_lock = threading.Lock()   # held during a call to the source; taken before _lock
        self._lock = threading.Lock()  # only for short, in-memory or local-file work
        self._settings_rev = 0
        self._cards = []
        self._fetched_at = None
        self._error = None

    # --- settings ---
    def get_settings(self):
        s = self._settings_store.load() or {}
        return {
            "source": s.get("source", settings_rules.DEFAULT_SOURCE),
            "url": s.get("url", ""),
            "api_key": s.get("api_key", ""),
            "verify_tls": s.get("verify_tls", True),
            "secret_set": bool(s.get("api_secret")),
        }

    def save_settings(self, raw):
        new = settings_rules.resolve(raw, self._settings_store.load() or {})
        with self._lock:
            self._settings_store.save(new)
            self._settings_rev += 1  # a fetch in progress is for the old settings: its result is dropped
            self._fetched_at = None  # invalidate the cache
            self._cards = []
            self._error = None
            self._icons = {}

    def check_settings(self, raw):
        """Try settings without saving them: {"sites", "skipped"} or {"error"}."""
        source = self._source_factory(settings_rules.resolve(raw, self._settings_store.load() or {}))
        try:
            cards = source.fetch()
        except SourceError as exc:
            return {"error": str(exc)}
        return {"sites": len(cards),
                "skipped": [{"name": name, "reason": reason} for name, reason in source.skipped[:MAX_SKIPPED]]}

    # --- layout ---
    def save_layout(self, raw):
        """Save a layout based on the current revision and return the new one.

        The client sends the whole layout, so saving one based on an older revision
        would silently undo what another device changed meanwhile.
        """
        layout = lay.normalize(raw)
        with self._layout_lock:
            rev = (self._layout_store.load() or {}).get("rev", 0)
            if raw.get("rev") != rev and not (rev == 0 and "rev" not in raw):
                raise lay.LayoutConflict("the layout was changed on another device")
            self._layout_store.save({**layout, "rev": rev + 1})
        return rev + 1

    # --- displayable state ---
    def state(self, force=False):
        settings = self._settings_store.load() or {}
        configured = settings_rules.is_configured(settings)
        error, stale = None, False
        if configured:
            error, stale = self._refresh(force)
        layout = self._layout_store.load() or lay.empty_layout()
        return {
            "configured": configured,
            "error": error,
            "stale": stale,
            "rev": layout.get("rev", 0),
            "columns": layout.get("columns", 1),
            "groups": layout["groups"],
            "items": lay.merge(self._cards if configured else [], layout),
        }

    def _refresh(self, force):
        """Read the cards again if they are old. One call to the source at a time, made without holding
        _lock: while it runs, the other tabs get the last data. Only the first read is waited for."""
        with self._lock:
            if self._fresh() and not force:
                return self._result()
            nothing_yet = self._fetched_at is None
        if not self._fetch_lock.acquire(blocking=nothing_yet):
            return self._result()
        try:
            while True:
                with self._lock:
                    if self._fresh() and (nothing_yet or not force):
                        return self._result()        # read by another tab while this one waited
                    settings, settings_rev = self._settings_store.load() or {}, self._settings_rev
                cards, error = None, None
                try:
                    cards = list(self._source_factory(settings).fetch())
                except SourceError as exc:
                    error = str(exc)
                with self._lock:
                    if settings_rev != self._settings_rev:
                        continue                     # the settings changed meanwhile: read with the new ones
                    if cards is not None:
                        self._cards = cards
                    self._error = error
                    self._fetched_at = self._clock()
                    return self._result()
        finally:
            self._fetch_lock.release()

    def _fresh(self):
        return self._fetched_at is not None and self._clock() - self._fetched_at < self._cache_seconds

    def _result(self):
        return self._error, self._error is not None

    def health(self):
        """State of each site, with a short cache. Only targets received from the source are checked."""
        if self._probe is None:
            return {}
        with self._lock:
            cards, settings_rev = list(self._cards), self._settings_rev
        with self._health_lock:
            now = self._clock()
            if self._health_at is None or self._health_for != settings_rev or now - self._health_at >= self._cache_seconds:
                with ThreadPoolExecutor(max_workers=16) as pool:
                    results = list(pool.map(lambda c: self._probe(c.target), cards))
                self._health = {c.id: r for c, r in zip(cards, results)}
                self._health_at, self._health_for = now, settings_rev
            return {c.id: self._health[c.id] for c in cards if c.id in self._health}

    ICON_TTL = 6 * 3600       # icon found
    ICON_MISS_TTL = 300       # not found (or backend down): retry sooner

    def icon(self, card_id):
        """(content_type, bytes) for a known card, otherwise None. The result is cached."""
        if self._fetch_icon is None:
            return None
        with self._lock:
            card = next((c for c in self._cards if c.id == card_id), None)
            icons = self._icons          # replaced when the settings change: a late result goes to the old one
            lock = self._icon_locks.setdefault(card_id, threading.Lock()) if card else None
        if card is None or not card.target:
            return None
        with lock:
            now = self._clock()
            hit = icons.get(card_id)
            if hit and hit[0] > now:
                return hit[1]
            result = self._fetch_icon(card.target)
            icons[card_id] = (now + (self.ICON_TTL if result else self.ICON_MISS_TTL), result)
            return result
