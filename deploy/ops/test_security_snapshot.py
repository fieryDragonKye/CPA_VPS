import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import security_snapshot as overview


class SnapshotTests(unittest.TestCase):
    def test_aggregate_privacy_and_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"events.sqlite"
            db = sqlite3.connect(path)
            db.execute("CREATE TABLE events(minute INTEGER,kind TEXT,hits INTEGER,source TEXT,last_at INTEGER,retry_until INTEGER)")
            db.executemany("INSERT INTO events VALUES(?,?,?,?,180,NULL)", [
                (0, "api_match", 1000, "private"), (0, "admin_invalid", 5, "private"),
                (60, "admin_invalid", 2, "private"), (90, "api_limit", 1, "private"),
                (120, "admin_limit", 2, "private"), (180, "api_blocked", 8, "private"),
                (180, "api_missing", 7, "private"), (180, "admin_busy", 1, "private")])
            db.commit()
            db.close()
            data = overview.security(path, 86400)
            self.assertNotIn("private", json.dumps(data))
            self.assertEqual(data.pop("history")["access"], [])
            self.assertEqual(data, dict(first=0, invalid=2, mismatch=0, limits=3,
                                        blocked=8, errors=1, matches=0, missing=7))

    def test_recent_history_is_bounded_and_pseudonymous(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE events(minute,kind,hits,source,last_at,retry_until)")
        db.executemany("INSERT INTO events VALUES(?,?,?,?,?,?)", [
            (60*n, "api_match", 2, bytes(16), 60*n+5, None) for n in range(100)])
        db.execute("INSERT INTO events VALUES(60,'admin_limit',1,?,65,965)", (bytes(16),))
        db.execute("INSERT INTO events VALUES(120,'admin_verified',1,?,125,NULL)", (bytes(16),))
        rows = overview.recent(db, 6000)
        self.assertEqual(len(rows["access"]), 80)
        self.assertEqual(len(rows["api"]), 80)
        self.assertEqual(rows["anomalies"], rows["limits"])
        self.assertEqual(rows["limits"][0]["retry"], 965)
        self.assertEqual(rows["api"][0]["source"], rows["limits"][0]["source"])
        self.assertNotIn(bytes(16).hex(), json.dumps(rows))

    def test_ssh_counts_without_addresses(self):
        with patch.object(overview.subprocess, "run") as run:
            run.return_value.stdout = b"Currently banned:\t2\nBanned IP list: 192.0.2.1"
            self.assertEqual(overview.ssh_counts(), {"sshd": 2, "sshd-password": 2})
            run.side_effect = FileNotFoundError()
            self.assertEqual(overview.ssh_counts(), {"sshd": None, "sshd-password": None})

    def test_partial_and_missing_services(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            row = dict(ts=180, available=740, cpu=1.2, disk=12, free=30000, swap=0,
                       containers={}, alerts=[], auth={"api": {"state":"active","pid":123}})
            (folder/"latest.json").write_text(json.dumps(row))
            (folder/"1970-01-01.jsonl").write_text("malformed\n"+json.dumps(row))
            with patch.object(overview, "RESOURCES", folder), patch.object(
                    overview, "DATABASE", folder/"missing"), patch.object(overview.subprocess, "run") as run:
                run.return_value.returncode = 0
                run.return_value.stdout = b""
                result = json.loads(overview.snapshot(86400))
            self.assertIsNone(result["events"])
            self.assertTrue(result["collector"])
            self.assertEqual(result["resources"]["points"], [[180, 1.2, 740, 12]])
            self.assertTrue(result["resources"]["services"]["api"])
            self.assertIsNone(result["resources"]["services"]["management"])
            self.assertNotIn("pid", json.dumps(result))
            self.assertFalse((folder/"missing").exists())
