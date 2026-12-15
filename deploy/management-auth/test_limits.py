import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import management_auth as auth


class Limits(unittest.TestCase):
    def setUp(self):
        for name, value in (
            ("management_failures", auth.Failures(5, 600, (900, 3600, 86400))),
            ("api_failures", auth.Failures(30, 300, (600, 3600, 86400), dedup=0)),
        ):
            replacement = patch.object(auth, name, value)
            replacement.start()
            self.addCleanup(replacement.stop)

    def test_key_rotation(self):
        with TemporaryDirectory() as tmp, patch.object(auth, "config_revision", None), \
                patch.object(auth, "api_hashes", frozenset()), \
                patch.object(auth, "management_hash", b""), patch.object(auth, "last_success", None), \
                patch.object(auth, "CPA_CONFIG", Path(tmp) / "config.yaml"):
            def replace_config(value):
                hashed = auth.bcrypt.hashpw(value.encode(), auth.bcrypt.gensalt(4)).decode()
                pending = Path(tmp) / "next"
                pending.write_text(auth.yaml.safe_dump({
                    "management": {"secret-key": hashed}, "access": {"api-keys": [value]}
                }), encoding="utf-8")
                pending.replace(auth.CPA_CONFIG)

            replace_config("first")
            self.assertEqual(auth.verify_management_key("first"), 204)
            self.assertEqual(auth.verify_management_key("first"), 204)
            replace_config("second")
            self.assertEqual(auth.verify_management_key("first"), 401)
            self.assertEqual(auth.verify_management_key("second"), 204)
            self.assertNotIn(auth.fingerprint_of("first"), auth.api_hashes)
            self.assertIn(auth.fingerprint_of("second"), auth.api_hashes)

    def test_busy_is_not_a_failure(self):
        headers = {"X-CPA-Peer": "192.0.2.9", "X-Management-Key": "test"}
        with patch.object(auth, "verify_management_key", return_value=429):
            self.assertEqual(auth.check_request("/verify", headers), (429, 0))
        self.assertFalse(auth.management_failures.entries)

    def test_peer_isolation(self):
        f = auth.Failures(1, 60, (60,))
        self.assertGreater(f.check("192.0.2.1", b"a"), 0)
        self.assertEqual(f.check("192.0.2.2"), 0)

    def test_history(self):
        with patch.object(auth, "monotonic") as clock:
            clock.return_value = 0
            f = auth.Failures(2, 60, (90, 150), capacity=2)
            for _ in range(10):
                self.assertFalse(f.check("a", b"x"))
            clock.return_value = 61
            self.assertFalse(f.check("a", b"y"))
            self.assertGreaterEqual(f.check("a", b"z"), 90)
            self.assertFalse(f.check("b", b"x"))
            clock.return_value = 152
            self.assertFalse(f.check("a", b"x"))
            self.assertGreaterEqual(f.check("a", b"y"), 150)
            f.check("c", b"x")
            self.assertEqual(len(f.entries), 2)

    def test_isolation(self):
        with patch.object(auth, "active_management_hash"), patch.object(
            auth, "api_hashes", {auth.fingerprint_of("valid")}
        ), patch.object(auth, "verify_management_key") as verify:
            def status(path, key):
                return auth.check_request(path, {"X-CPA-Peer": "192.0.2.3",
                    "Authorization": "Bearer " + key})[0]
            verify.return_value = 401
            for _ in range(10):
                self.assertEqual(status("/verify", ""), 401)
            for n in range(4):
                self.assertEqual(status("/verify", str(n)), 401)
            verify.return_value = 204
            self.assertEqual(status("/verify", "ok"), 204)
            verify.return_value = 401
            for n in range(5):
                self.assertEqual(status("/verify", str(n)), 429 if n == 4 else 401)
            for n in range(30):
                self.assertEqual(status("/check-api", "bad"), 429 if n == 29 else 204)
            self.assertEqual(status("/check-api", "valid"), 204)


if __name__ == "__main__":
    unittest.main()
