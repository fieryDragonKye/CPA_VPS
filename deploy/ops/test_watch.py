import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import resource_watch as watch


class Checks(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)

    def create(self, name):
        p = self.base / name
        p.parent.mkdir(exist_ok=True)
        p.write_bytes(b"sample")
        os.chown(p, 10001, 10001)
        return p

    def test_only_old_closed_files(self):
        now = time.time() + 90000
        old = self.create("request-log-parts-request-body-12/body-83.tmp")
        held = self.create("request-body-52.tmp")
        keep = self.create("unknown.tmp")
        link = self.base / "response-body-39.tmp"
        link.symlink_to(keep)
        with held.open():
            opened = watch.opened()
            self.assertEqual(watch.reclaim(self.base, 1, now, opened, True), 0)
            self.assertEqual(watch.reclaim(self.base, now, time.time(), opened, True), 0)
            self.assertEqual(watch.reclaim(self.base, now, now, opened, True), 6)
        self.assertFalse(old.exists())
        self.assertTrue(held.exists() and link.is_symlink() and keep.exists())

    def test_error_budget(self):
        err = self.create("error-v1-responses-123.log")
        keep = self.create("main.log")
        watch.reclaim(self.base, 1, time.time()+7200, set(), True, 1)
        self.assertFalse(err.exists())
        self.assertTrue(keep.exists())

    def test_history(self):
        with patch.object(watch, "STATE", self.base):
            for day in range(32):
                watch.save({"ts": day*86400})
            files = sorted(self.base.glob("*.jsonl"))
            self.assertEqual(len(files), 32)
            limit = sum(f.stat().st_size for f in files)
            with patch.object(watch, "HISTORY_BYTES", limit):
                watch.save({"ts": 32*86400})
            self.assertFalse(files[0].exists())
            self.assertTrue(files[-1].exists())
            self.assertLessEqual(sum(f.stat().st_size for f in self.base.glob("*.jsonl")), limit)
            watch.save({"ts": 33*86400, "disk": 90})
            self.assertFalse((self.base/"1970-02-03.jsonl").exists())
            self.assertEqual(watch.json.loads((self.base/"latest.json").read_text())["disk"], 90)

    def test_signals(self):
        with patch.object(watch, "STATE", self.base), patch.object(watch, "ROOT", self.base), \
                patch.object(watch, "containers", return_value=({}, 0)):
            watch.save({"ts": 1, "oom": -1})
            watch.main()
            flags = watch.json.loads((self.base/"latest.json").read_text())["alerts"]
            self.assertIn("host-oom", flags)
            self.assertIn("sample-gap", flags)


if __name__ == "__main__":
    unittest.main()
