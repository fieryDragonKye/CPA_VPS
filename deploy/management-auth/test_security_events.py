import os
from pathlib import Path
import socket
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import management_auth as auth
import security_events as events


class SecurityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.secret = events.identity(self.folder)
        self.channel = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.addCleanup(self.channel.close)
        self.channel.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
        self.channel.settimeout(1)
        address = str(self.folder / "events.sock")
        self.channel.bind(address)
        for name, value in [
            ("EVENT_SOCKET", address),
            ("management_failures", auth.Failures(2, 60, (60,))),
            ("api_failures", auth.Failures(2, 60, (60,), dedup=0)),
        ]:
            p = patch.object(auth, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.headers = {"X-CPA-Peer": "192.0.2.23", "Authorization": "Bearer example-private-value"}

    def event(self):
        return events.receive(self.channel, self.secret, os.getuid())

    def test_limit_start_and_repeats(self):
        with patch.object(auth, "active_credentials", return_value=set()):
            for status, kind in [(204, "api_mismatch"), (429, "api_limit"), (429, "api_blocked")]:
                result, seconds = auth.check_request("/check-api", self.headers)
                self.assertEqual(result, status)
                event = self.event()
                self.assertEqual((event[0], event[2]), (kind, seconds))
        with patch.object(auth, "active_credentials", return_value={auth.fingerprint_of("example-private-value")}):
            self.assertEqual(auth.check_request("/check-api", self.headers), (204, 0))
            self.assertEqual(self.event()[0], "api_match")
        self.assertEqual(auth.check_request("/check-api", {"X-CPA-Peer": "::1"}), (204, 0))
        self.assertEqual(self.event()[0], "api_missing")

    def test_management(self):
        with patch.object(auth, "verify_management_key", side_effect=[204, 429, 401, 401]):
            for expected, kind in [(204, "admin_verified"), (429, "admin_busy"),
                                    (401, "admin_invalid"), (429, "admin_limit"), (429, "admin_blocked")]:
                self.headers["Authorization"] += "x"
                self.assertEqual(auth.check_request("/verify", self.headers)[0], expected)
                self.assertEqual(self.event()[0], kind)

    def test_unavailable_or_saturated_receiver(self):
        with patch.object(auth, "active_credentials", side_effect=OSError):
            self.assertEqual(auth.check_request("/check-api", self.headers), (503, 0))
            self.assertEqual(self.event()[0], "api_error")
        with patch.object(auth, "emit_event", side_effect=BlockingIOError):
            self.assertEqual(auth.check_request("/verify", {"X-CPA-Peer": "::1"}), (401, 0))
        self.channel.close()
        with patch.object(auth, "verify_management_key", return_value=204):
            self.assertEqual(auth.check_request("/verify", self.headers), (204, 0))

    def test_uid_and_packet_validation(self):
        auth.check_request("/verify", {"X-CPA-Peer": "::1"})
        self.assertIsNone(events.receive(self.channel, self.secret, os.getuid()+1))
        for packet in (b"invalid", b"x"*128, b"x"*24,
                       events.HEADER.pack(b"api_match", 10) + bytes(4)):
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
                sender.sendto(packet, auth.EVENT_SOCKET)
            self.assertIsNone(self.event())

    def test_privacy_and_persistence(self):
        with patch.object(auth, "verify_management_key", return_value=204):
            auth.check_request("/verify", self.headers)
            kind, source, wait = self.event()
            auth.check_request("/verify", dict(self.headers, **{"X-CPA-Peer": "::ffff:192.0.2.23"}))
            self.assertEqual(self.event()[1], source)
        db = events.History(self.folder)
        db.write([(10, kind, source, wait), (59, kind, source, wait), (60, kind, source, wait)])
        db.db.close()
        self.assertEqual(events.identity(self.folder), self.secret)
        db = events.History(self.folder)
        self.addCleanup(db.db.close)
        self.assertEqual(db.db.execute("SELECT minute,hits,first_at,last_at FROM events ORDER BY minute").fetchall(),
                         [(0, 2, 10, 59), (60, 1, 60, 60)])
        contents = (self.folder / "security.sqlite").read_bytes()
        for raw in (b"192.0.2.23", b"example-private-value", self.secret):
            self.assertNotIn(raw, contents)

    def test_size_eviction_not_age(self):
        db = events.History(self.folder, budget=512*1024)
        self.addCleanup(db.db.close)
        def batch(first):
            db.write([(i*60, "admin_invalid", bytes(16), 0) for i in range(first, first+128)])
        batch(0)
        self.assertEqual(db.db.execute("SELECT min(minute) FROM events").fetchone()[0], 0)
        for n in range(128, 40000, 128):
            batch(n)
        oldest, newest = db.db.execute("SELECT min(minute),max(minute) FROM events").fetchone()
        self.assertGreater(oldest, 0)
        self.assertEqual(newest, (n+127)*60)
        self.assertLessEqual((self.folder / "security.sqlite").stat().st_size, 512*1024)
        self.assertEqual(db.db.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_storage_failures_and_recovery(self):
        db = events.History(self.folder)
        self.addCleanup(db.db.close)
        row = [(60, "api_match", bytes(16), 0)]
        with patch.object(events.os, "statvfs", return_value=SimpleNamespace(f_bavail=0, f_frsize=4096)):
            with self.assertRaises(OSError):
                events.flush(db, row)
        lock = sqlite3.connect(self.folder / "security.sqlite")
        try:
            lock.execute("BEGIN IMMEDIATE")
            with self.assertRaises(sqlite3.OperationalError):
                db.write(row)
        finally:
            lock.close()
        db.write(row)
        self.assertEqual(db.db.execute("SELECT hits FROM events").fetchone()[0], 1)

    def test_receiver(self):
        auth.check_request("/verify", {"X-CPA-Peer": "::1"})
        auth.check_request("/verify", {"X-CPA-Peer": "::1"})
        steps = iter([False, False, True])
        with patch.object(events.os, "statvfs", return_value=SimpleNamespace(f_bavail=2**20, f_frsize=4096)):
            events.collect(self.channel, self.folder, lambda: next(steps), os.getuid())
        db = sqlite3.connect(self.folder / "security.sqlite")
        self.addCleanup(db.close)
        self.assertEqual(db.execute("SELECT kind,hits FROM events").fetchone(), ("admin_missing", 2))


if __name__ == "__main__":
    unittest.main()
