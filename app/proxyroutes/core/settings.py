"""Rules for the source settings. Pure: no I/O.

`source` says what is read. "caddy" and "traefik" are the OPNsense plugins (names kept from 1.3.0);
the "_api" ones are standalone proxies. For them, `api_key`/`api_secret` hold the user (or email) and
password: required for Nginx Proxy Manager, optional for the others.
"""
import re
from urllib.parse import urlparse

from .layout import LayoutError

# source -> kind of server
KINDS = {"caddy": "opnsense", "traefik": "opnsense", "traefik_api": "traefik", "npm_api": "npm", "caddy_api": "caddy"}
NEED_LOGIN = ("opnsense", "npm")
DEFAULT_SOURCE = "caddy"   # settings saved before 1.3.0 have no source


def _kind(settings):
    return KINDS.get(settings.get("source", DEFAULT_SOURCE))


def is_configured(settings):
    if not settings.get("url"):
        return False
    return _kind(settings) not in NEED_LOGIN or bool(settings.get("api_key") and settings.get("api_secret"))


def _url(value):
    url = str(value).strip().rstrip("/")
    if not url:
        return ""
    try:
        parsed = urlparse(url)
        parsed.port   # raises ValueError if it is not a number
        valid = parsed.scheme in ("http", "https") and parsed.hostname and not re.search(r"\s", url)
    except ValueError:
        valid = False
    if not valid:
        raise LayoutError("Invalid URL (expected form: https://address, no spaces)")
    if "@" in parsed.netloc:
        raise LayoutError("Enter the user and password in their own fields, not in the URL")
    return url


def resolve(raw, old):
    """Validate settings from the client; a blank secret means the stored one, if it may be used."""
    if not isinstance(raw, dict):
        raise LayoutError("settings are invalid")
    source = raw.get("source", old.get("source", DEFAULT_SOURCE))
    if not isinstance(source, str) or source not in KINDS:
        raise LayoutError("Invalid source (expected: " + ", ".join(KINDS) + ")")
    new = {
        "source": source,
        "url": _url(raw.get("url", "")),
        "api_key": str(raw.get("api_key", "")).strip(),
        "api_secret": str(raw.get("api_secret") or ""),
        "verify_tls": bool(raw.get("verify_tls", True)),
    }
    optional = KINDS[source] not in NEED_LOGIN
    name = "API secret" if KINDS[source] == "opnsense" else "password"
    if optional and not new["api_key"]:
        new["api_secret"] = ""
    elif not new["api_secret"] and old.get("api_secret"):
        # The stored secret only ever goes to the server, and with the TLS check, it was entered for.
        if _kind(old) != KINDS[source]:
            raise LayoutError(f"Enter the {name} again when changing the source")
        if new["url"] != old.get("url", ""):
            raise LayoutError(f"Enter the {name} again when changing the URL")
        if old.get("verify_tls", True) and not new["verify_tls"]:
            raise LayoutError(f"Enter the {name} again when turning off certificate verification")
        new["api_secret"] = old["api_secret"]
    if optional and new["api_key"] and not new["api_secret"]:
        raise LayoutError("Enter the password too, or leave the user empty")
    return new
