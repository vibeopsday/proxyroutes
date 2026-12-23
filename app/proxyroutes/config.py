"""Environment configuration, validated at startup."""
import re
from dataclasses import dataclass
from pathlib import Path


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    bind_addr: str
    port: int
    data_dir: Path
    poll_seconds: int
    cache_seconds: int
    source_timeout: int
    health_timeout: int
    allowed_hosts: frozenset
    version: str


def _int(env, name, default, lo, hi):
    raw = env.get(name) or default      # empty in a compose file = not set
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ConfigError(f"{name} must be an integer, got: {raw!r}")
    if not lo <= value <= hi:
        raise ConfigError(f"{name} must be between {lo} and {hi}, got: {value}")
    return value


def _hosts(env, name):
    hosts = frozenset(h.strip().lower() for h in env.get(name, "").split(",") if h.strip())
    for host in hosts:
        if not re.fullmatch(r"[a-z0-9_-]+(\.[a-z0-9_-]+)*", host):
            raise ConfigError(f"{name} takes names separated by commas, without scheme or port, got: {host!r}")
    return hosts | {"localhost"}


def _version(path):
    """The image points VERSION_FILE to its copy of VERSION; without one the program runs from the sources."""
    if not path:
        return "dev"
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise ConfigError(f"VERSION_FILE cannot be read: {exc}")


def load(env):
    """Build a Config from a dict (e.g. os.environ)."""
    data_dir = env.get("DATA_DIR")
    if not data_dir:
        raise ConfigError("DATA_DIR is required")
    data_dir = Path(data_dir)
    if not data_dir.is_dir():
        raise ConfigError(f"DATA_DIR does not exist or is not a directory: {data_dir}")
    bind_addr = env.get("BIND_ADDR")
    if not bind_addr:
        raise ConfigError("BIND_ADDR is required")
    return Config(
        bind_addr=bind_addr,
        port=_int(env, "PORT", None, 1, 65535),
        data_dir=data_dir,
        poll_seconds=_int(env, "POLL_SECONDS", 30, 5, 3600),
        cache_seconds=_int(env, "CACHE_SECONDS", 5, 0, 600),
        source_timeout=_int(env, "SOURCE_TIMEOUT", env.get("OPNSENSE_TIMEOUT") or 10, 1, 120),
        health_timeout=_int(env, "HEALTH_TIMEOUT", 3, 1, 30),
        allowed_hosts=_hosts(env, "ALLOWED_HOSTS"),
        version=_version(env.get("VERSION_FILE")),
    )
