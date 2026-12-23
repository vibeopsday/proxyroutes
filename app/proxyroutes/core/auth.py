"""Optional password for the page. Off until one is set.

Stored: a random salt with the scrypt hash of the password, and the key that signs the sessions.
A session is its expiry time plus a signature, so it survives a restart; a new password makes a
new key, which ends every session.
"""
import hashlib
import hmac
import secrets
import threading

MIN_LENGTH, MAX_LENGTH = 8, 200
SESSION_SECONDS = 30 * 24 * 3600
FREE_TRIES, PAUSE_SECONDS = 5, 30    # after five wrong passwords from an address, one try every 30 s
MAX_ADDRESSES = 1000
LOGGED_IN = "logged in"              # counted apart, so that guessing from outside does not block a change


class AuthError(Exception):
    pass


class TooManyTries(AuthError):
    pass


def _hash(password, salt):
    return hashlib.scrypt(password.encode("utf-8", "surrogatepass"), salt=bytes.fromhex(salt), n=2 ** 14, r=8, p=1).hex()


class Auth:
    def __init__(self, store, clock):
        self._store = store      # must raise if the file cannot be read: never open the page by mistake
        self._clock = clock      # seconds since the epoch: sessions outlive the process
        self._lock = threading.Lock()   # one password check at a time: each one is slow on purpose
        self._tries = {}                # address -> (wrong passwords, blocked until)

    def enabled(self):
        return bool((self._store.load() or {}).get("hash"))

    def allows(self, token):
        """May a request with this session token (or None) go on?"""
        saved = self._store.load() or {}
        if not saved.get("hash"):
            return True
        expires, _, signature = (token or "").partition(".")
        if not (expires.isascii() and expires.isdecimal() and len(expires) < 12 and signature.isascii()):
            return False
        return hmac.compare_digest(signature, self._sign(saved, expires)) and self._clock() < int(expires)

    def login(self, password, address=""):
        """-> session token."""
        with self._lock:
            saved = self._store.load() or {}
            self._check(saved, password, address)
            return self._session(saved)

    def change(self, current, new):
        """Set, change or (new = "") remove the password. -> session token, None after a removal."""
        if not isinstance(new, str) or (new and not MIN_LENGTH <= len(new) <= MAX_LENGTH):
            raise AuthError(f"The password must have {MIN_LENGTH} to {MAX_LENGTH} characters")
        with self._lock:
            saved = self._store.load() or {}
            if saved.get("hash"):
                self._check(saved, current, LOGGED_IN)
            if not new:
                self._store.save({"version": 1})
                return None
            salt = secrets.token_hex(16)
            saved = {"version": 1, "salt": salt, "hash": _hash(new, salt), "key": secrets.token_hex(32)}
            self._store.save(saved)
            return self._session(saved)

    def logout(self):
        """A new signing key ends every session, on all devices: a cookie copied before is worthless."""
        with self._lock:
            saved = self._store.load() or {}
            if saved.get("hash"):
                self._store.save({**saved, "key": secrets.token_hex(32)})

    def _note_wrong(self, address):
        wrong = self._tries.pop(address, (0, 0))[0] + 1
        self._tries[address] = (wrong, self._clock() + PAUSE_SECONDS if wrong >= FREE_TRIES else 0)
        if len(self._tries) > MAX_ADDRESSES:
            del self._tries[next(iter(self._tries))]     # the oldest

    def _check(self, saved, password, address):
        if not saved.get("hash"):
            raise AuthError("No password is set")
        if self._clock() < self._tries.get(address, (0, 0))[1]:
            raise TooManyTries(f"Too many wrong passwords, try again in {PAUSE_SECONDS} seconds")
        if not isinstance(password, str) or len(password) > MAX_LENGTH \
                or not hmac.compare_digest(_hash(password, saved["salt"]), saved["hash"]):
            self._note_wrong(address)
            raise AuthError("Wrong password")
        self._tries.pop(address, None)

    def _session(self, saved):
        expires = str(int(self._clock()) + SESSION_SECONDS)
        return f"{expires}.{self._sign(saved, expires)}"

    @staticmethod
    def _sign(saved, expires):
        return hmac.new(bytes.fromhex(saved["key"]), expires.encode(), hashlib.sha256).hexdigest()
