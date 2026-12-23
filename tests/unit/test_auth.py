import unittest

from proxyroutes.core.auth import SESSION_SECONDS, Auth, AuthError, TooManyTries
from tests.unit.test_core import MemStore


class AuthTests(unittest.TestCase):
    def setUp(self):
        self.now, self.store = [1000.0], MemStore()
        self.auth = Auth(self.store, lambda: self.now[0])

    def test_off_until_a_password_is_set(self):
        self.assertFalse(self.auth.enabled())
        self.assertTrue(self.auth.allows(None))
        with self.assertRaises(AuthError):
            self.auth.login("")
        token = self.auth.change(None, "correct horse")
        self.assertTrue(self.auth.enabled())
        self.assertTrue(self.auth.allows(token))
        self.assertNotIn("correct horse", str(self.store.data))
        for bad in (None, "", ".", token + "0", "9" + token, "x." + token.split(".")[1], token.split(".")[0], "²." + "a", "1.é"):
            self.assertFalse(self.auth.allows(bad), bad)

    def test_sessions_expire_survive_a_restart_and_end_with_the_password(self):
        self.auth.change(None, "correct horse")
        token = self.auth.login("correct horse")
        self.assertTrue(Auth(self.store, lambda: self.now[0]).allows(token))
        self.now[0] += SESSION_SECONDS
        self.assertFalse(self.auth.allows(token))
        token = self.auth.login("correct horse")
        with self.assertRaises(AuthError):
            self.auth.change("wrong", "another one")
        new = self.auth.change("correct horse", "another one")
        self.assertEqual((self.auth.allows(token), self.auth.allows(new)), (False, True))
        self.assertIsNone(self.auth.change("another one", ""))
        self.assertTrue(self.auth.allows(None))

    def test_guessing_is_slowed_down(self):
        self.auth.change(None, "correct horse")
        for _ in range(5):
            with self.assertRaises(AuthError):
                self.auth.login("wrong")
        with self.assertRaises(TooManyTries):
            self.auth.login("correct horse")
        self.now[0] += 30
        self.auth.login("correct horse")
        for _ in range(5):
            with self.assertRaises(AuthError):
                self.auth.change("wrong", "another one")
        with self.assertRaises(TooManyTries):
            self.auth.change("correct horse", "another one")

    # Regression: anyone could keep the owner out by guessing wrong all the time.
    def test_one_address_does_not_block_the_others_or_a_logged_in_user(self):
        self.auth.change(None, "correct horse")
        for _ in range(5):
            with self.assertRaises(AuthError):
                self.auth.login("wrong", "10.0.0.66")
        with self.assertRaises(TooManyTries):
            self.auth.login("correct horse", "10.0.0.66")
        self.auth.login("correct horse", "10.0.0.5")
        self.auth.change("correct horse", "another one")
        for n in range(3000):                       # the table of addresses does not grow without end
            self.auth._note_wrong(str(n))
        self.assertLessEqual(len(self.auth._tries), 1000)

    # Regression: a copied session went on working after logging out.
    def test_logout_ends_the_sessions_but_keeps_the_password(self):
        token = self.auth.change(None, "correct horse")
        self.auth.logout()
        self.assertFalse(self.auth.allows(token))
        self.assertTrue(self.auth.allows(self.auth.login("correct horse")))

    def test_password_length(self):
        for bad in ("short", "x" * 201, None, 5):
            with self.assertRaises(AuthError):
                self.auth.change(None, bad)


if __name__ == "__main__":
    unittest.main()
