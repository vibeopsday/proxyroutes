"""Domain logic: discovered cards + saved layout -> displayable list.

Pure: no I/O. The saved layout:
  {"version": 1,
   "rev": int,   # grows with every save; see Service.save_layout
   "columns": 1..4,
   "groups": [{"id": str, "name": str, "column": 0..3}],
   "items":  [{"id", "group": id|None, "column": int (ungrouped only), "hidden": bool,
               "title": str, "icon": str, "link": str, "label": str, "url": str}]}
`title` is the user-chosen name (empty = default); `link` is a user-chosen address the
card opens instead of the generated one (empty = default); `label`/`url` are the last
values seen, used when the card disappears from the source.
"""
import re
from dataclasses import dataclass

VERSION = 1
MAX_GROUPS = 100
MAX_ITEMS = 2000
MAX_TEXT = 200
MAX_COLUMNS = 4
MAX_LINK = 2000


class LayoutError(Exception):
    pass


class LayoutConflict(Exception):
    """The layout was changed by someone else since the client read it."""


@dataclass(frozen=True)
class Card:
    id: str
    label: str
    url: str
    upstream: str = ""   # ip:port of the server behind the proxy
    check_url: str = ""  # set when the server cannot be reached directly (container names): asked through the proxy

    @property
    def target(self):
        """What the health check and the icon search contact."""
        return self.check_url or self.upstream


def empty_layout():
    return {"version": VERSION, "columns": 1, "groups": [], "items": []}


def _text(value, field):
    if not isinstance(value, str) or len(value) > MAX_TEXT:
        raise LayoutError(f"{field} is invalid")
    return value.strip()


def _safe_url(value, field, max_len):
    if not isinstance(value, str) or len(value) > max_len:
        raise LayoutError(f"{field} is invalid")
    value = value.strip()
    if value and (not value.startswith(("http://", "https://")) or re.search(r"\s", value)):
        raise LayoutError(f"{field} must be an http:// or https:// address without spaces")
    return value


def _column(value):
    """The chosen column, kept even if fewer are shown now: the page puts it in the last one."""
    try:
        return max(0, min(MAX_COLUMNS - 1, int(value)))
    except (TypeError, ValueError):
        raise LayoutError("column is invalid")


def normalize(raw):
    """Validate a layout received from the client and return it cleaned."""
    if not isinstance(raw, dict):
        raise LayoutError("layout is invalid")
    groups_in, items_in = raw.get("groups", []), raw.get("items", [])
    if not isinstance(groups_in, list) or not isinstance(items_in, list):
        raise LayoutError("groups and items must be lists")
    if len(groups_in) > MAX_GROUPS or len(items_in) > MAX_ITEMS:
        raise LayoutError("too many elements")

    try:
        columns = max(1, min(MAX_COLUMNS, int(raw.get("columns", 1))))
    except (TypeError, ValueError):
        raise LayoutError("columns is invalid")

    groups, group_ids = [], set()
    for g in groups_in:
        if not isinstance(g, dict):
            raise LayoutError("group is invalid")
        gid = _text(g.get("id"), "group.id")
        if not gid or gid in group_ids:
            raise LayoutError("group id is missing or duplicated")
        group_ids.add(gid)
        groups.append({"id": gid, "name": _text(g.get("name", ""), "group.name"),
                       "column": _column(g.get("column", 0))})

    items, item_ids = [], set()
    for it in items_in:
        if not isinstance(it, dict):
            raise LayoutError("item is invalid")
        iid = _text(it.get("id"), "item.id")
        if not iid or iid in item_ids:
            raise LayoutError("item id is missing or duplicated")
        item_ids.add(iid)
        group = it.get("group")
        if group is not None and group not in group_ids:
            group = None
        items.append({
            "id": iid,
            "group": group,
            "column": _column(it.get("column", 0)),
            "hidden": bool(it.get("hidden", False)),
            "title": _text(it.get("title", ""), "item.title"),
            "icon": _text(it.get("icon", ""), "item.icon")[:8],
            "label": _text(str(it.get("label", ""))[:MAX_TEXT], "item.label"),   # from the source: never blocks saving
            "link": _safe_url(it.get("link", ""), "link", MAX_LINK),
            "url": _safe_url(it.get("url", ""), "url", MAX_LINK),
        })
    return {"version": VERSION, "columns": columns, "groups": groups, "items": items}


def merge(cards, layout):
    """Return the items to display, in layout order.

    New cards are appended at the end, ungrouped. Cards that disappeared from
    the source stay, marked `available=False`. A site that was deleted and added
    again (or imported into another proxy plugin) has a new id: a new card with the
    address of a disappeared one takes its place.
    """
    current = {c.id: c for c in cards}
    seen = {it["id"] for it in layout["items"]}
    new_by_url = {c.url: c for c in cards if c.id not in seen}
    result = []
    for it in layout["items"]:
        card = current.get(it["id"]) or new_by_url.pop(it["url"], None)
        if card:
            seen.add(card.id)
        result.append({
            "id": card.id if card else it["id"],
            "group": it["group"],
            "column": it.get("column", 0),   # only matters for ungrouped cards
            "hidden": it["hidden"],
            "custom_title": it["title"],
            "icon": it.get("icon", ""),
            "custom_link": it.get("link", ""),
            "label": card.label if card else it["label"],
            "upstream": card.upstream if card else "",
            "url": card.url if card else it["url"],
            "available": card is not None,
        })
    for card in cards:
        if card.id not in seen:
            result.append({
                "id": card.id, "group": None, "column": 0, "hidden": False, "custom_title": "", "icon": "", "custom_link": "",
                "label": card.label, "url": card.url, "upstream": card.upstream, "available": True,
            })
    return result
