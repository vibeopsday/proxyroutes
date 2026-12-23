"""Turns the routes of a standalone proxy into cards: one per exact host name, with the best address for it."""
import re

from ..core.layout import Card

MAX_REASON = 200
DOMAIN = re.compile(r"[a-z0-9._-]{1,200}")      # the host is also the card id, which the layout limits to 200
PLAIN_PATH = re.compile(r"/[A-Za-z0-9._~/-]*")
STANDARD_PORT = {"http": "80", "https": "443"}
NO_HOST = "the rule has no exact host name"


def is_exact(host):
    return bool(DOMAIN.fullmatch(host))


class SiteList:
    def __init__(self):
        self._best = {}
        self._skipped = {}

    def add(self, host, scheme, port, upstream, label, path=None):
        """`path` is None when the route takes the whole site; an unusable path opens the start page."""
        other = port != STANDARD_PORT[scheme]
        # the whole site before a path, the standard port before others, https before http
        rank = (path is not None, other, scheme != "https", label)
        if host not in self._best or rank < self._best[host][0]:
            shown = path if path and PLAIN_PATH.fullmatch(path) else ""
            url = f"{scheme}://{host}{f':{port}' if other else ''}{shown}"
            self._best[host] = (rank, Card(host, label, url, upstream, check_url=url))

    def skip(self, name, reason):
        self._skipped.setdefault(name, reason[:MAX_REASON])

    def cards(self):
        return [card for _, (_, card) in sorted(self._best.items())]

    def skipped(self):
        """[(name, reason)] of what has no card."""
        return [(name, reason) for name, reason in sorted(self._skipped.items()) if name not in self._best]
