"""JSON storage in a file, with atomic writes."""
import json
import logging
import os
import tempfile
from pathlib import Path

log = logging.getLogger(__name__)


class JsonFileStore:
    def __init__(self, path, mode=0o644, keep_corrupt=False):
        """`keep_corrupt`: raise on a corrupt file instead of setting it aside and starting without it."""
        self._path = Path(path)
        self._mode = mode
        self._keep_corrupt = keep_corrupt

    def load(self):
        """Return the saved dict, or None if missing or corrupt.

        A corrupt file is renamed to `.bad`, not deleted. A read error (disk,
        permissions) is raised: the content may be fine, so it must stay in place.
        """
        try:
            with open(self._path, encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("root is not an object")
            return data
        except FileNotFoundError:
            return None
        except ValueError as exc:
            if self._keep_corrupt:
                raise
            bad = self._path.with_name(self._path.name + ".bad")
            log.warning("invalid file %s (%s); moved to %s", self._path.name, exc, bad.name)
            try:
                os.replace(self._path, bad)
            except OSError:
                pass
            return None

    def save(self, data):
        fd, tmp = tempfile.mkstemp(dir=self._path.parent, prefix=self._path.name + ".")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, self._mode)
            os.replace(tmp, self._path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
