"""Reachability check of a site: TCP to its server, or a request through the proxy."""
import http.client
import socket
import ssl
from urllib.parse import urlsplit

GATEWAY_ERRORS = (502, 503, 504)    # what a proxy answers when the server behind it does not


def split_target(target):
    """"host:port" / "host" / "[::1]:port" -> (host, port); missing port = 80 (HTTP)."""
    target = target.strip()
    if target.startswith("["):                       # bracketed IPv6
        host, _, rest = target[1:].partition("]")
        port = rest[1:] if rest.startswith(":") else ""
    elif target.count(":") == 1:
        host, port = target.split(":")
    else:                                            # plain host or IPv6 without port
        host, port = target, ""
    return host, int(port) if port else 80


def _probe_url(url, timeout):
    """For sites whose server has no address known here. {"up": None} = the name does not resolve from
    here, which says nothing about the site. No credentials are sent, so the certificate is not verified."""
    try:
        parts = urlsplit(url)
        if parts.scheme == "https":
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            conn = http.client.HTTPSConnection(parts.netloc, timeout=timeout, context=ctx)
        else:
            conn = http.client.HTTPConnection(parts.netloc, timeout=timeout)
        try:
            conn.request("GET", parts.path or "/", headers={"User-Agent": "proxyroutes-check"})
            return {"up": conn.getresponse().status not in GATEWAY_ERRORS}
        finally:
            conn.close()
    except socket.gaierror:
        return {"up": None}
    except (OSError, ValueError, http.client.HTTPException):
        return {"up": False}


def probe(target, timeout):
    """Check "ip:port", or an address when it is a URL.

    For ip:port, return {"up": bool}: True if the destination accepts TCP connections.

    The server behind the proxy is checked, not the public address, which the
    proxy always answers. Independent of the backend scheme (http/https).
    """
    if "://" in target:
        return _probe_url(target, timeout)
    try:
        host, port = split_target(target)
        with socket.create_connection((host, port), timeout=timeout):
            return {"up": True}
    except (OSError, ValueError, OverflowError):
        return {"up": False}
