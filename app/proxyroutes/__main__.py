import logging
import os
import sys
import time

from . import config
from .adapters.opnsense import OpnsenseSource
from .adapters.caddy import CaddySource
from .adapters.icons import IconFetcher
from .adapters.npm import NpmSource
from .adapters.probe import probe
from .adapters.storage import JsonFileStore
from .adapters.traefik import TraefikSource
from .core.auth import Auth
from .core.service import Service
from .web.server import create_server


def make_source(settings, timeout, npm_tokens):
    source = settings.get("source")
    if source == "traefik_api":
        return TraefikSource(settings, timeout)
    if source == "caddy_api":
        return CaddySource(settings, timeout)
    if source == "npm_api":
        return NpmSource(settings, timeout, npm_tokens)
    return OpnsenseSource(settings, timeout)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        cfg = config.load(os.environ)
    except config.ConfigError as exc:
        print(f"Invalid configuration: {exc}", file=sys.stderr)
        return 2
    npm_tokens = {}    # in memory only: a restart logs in again
    service = Service(
        settings_store=JsonFileStore(cfg.data_dir / "settings.json", mode=0o600),
        layout_store=JsonFileStore(cfg.data_dir / "layout.json"),
        source_factory=lambda s: make_source(s, cfg.source_timeout, npm_tokens),
        clock=time.monotonic,
        cache_seconds=cfg.cache_seconds,
        probe=lambda target: probe(target, cfg.health_timeout),
        fetch_icon=IconFetcher(cfg.health_timeout).fetch,
    )
    auth = Auth(JsonFileStore(cfg.data_dir / "auth.json", mode=0o600, keep_corrupt=True), time.time)
    server = create_server(cfg.bind_addr, cfg.port, service, auth, cfg.poll_seconds, cfg.allowed_hosts,
                           cfg.version)
    logging.info("version %s, listening on %s:%d, data in %s", cfg.version, cfg.bind_addr, cfg.port, cfg.data_dir)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
