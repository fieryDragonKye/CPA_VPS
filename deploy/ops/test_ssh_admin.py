import sqlite3
import unittest
from unittest.mock import patch
from ssh_admin import Control


class AdminTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.ip = "192.0.2.12"
        self.peer = "198.51.100.2"
        self.data = {"sshd": [self.ip], "sshd-password": [self.ip, "2001:db8::2"]}
        self.calls = []
        self.admin = Control(self.db, self.run_fake)
        self.target = dict(jail="sshd-password", ip=self.ip)

    def run_fake(self, *args):
        self.calls.append(args)
        if args[0] == "get":
            return " ".join(self.data[args[1]])
        self.data[args[1]].remove(args[3])
        return "1"

    def prepare(self):
        token = self.admin.handle(self.peer, dict(action="prepare", **self.target))["token"]
        return dict(action="release", token=token, confirm=self.ip, **self.target)

    def test_scoped_and_once(self):
        body = self.prepare()
        self.assertTrue(self.admin.handle(self.peer, body)["released"])
        self.assertEqual(self.admin.handle(self.peer, body)["error"], "rejected")
        view = self.admin.handle(self.peer, dict(action="list"))
        self.assertEqual([x["result"] for x in view["audit"]], ["rejected", "released", "started"])
        self.assertEqual(view["total"], 2)
        self.assertEqual([x for x in self.calls if x[0]=="set"], [("set","sshd-password","unbanip",self.ip)])

    def test_binding(self):
        for change in (dict(confirm=""),dict(jail="sshd"),dict(ip="192.0.2.1"),dict(token="bad")):
            self.assertEqual(self.admin.handle(self.peer,self.prepare() | change)["error"], "rejected")
        self.assertEqual(self.admin.handle("192.0.2.2",self.prepare())["error"], "rejected")
        self.assertFalse(any(x[0]=="set" for x in self.calls))

    def test_expired(self):
        with patch("ssh_admin.time.monotonic",side_effect=[0,60]):
            self.assertEqual(self.admin.handle(self.peer,self.prepare())["error"], "rejected")
        self.assertFalse(any(x[0]=="set" for x in self.calls))

    def test_removed(self):
        body = self.prepare()
        self.data["sshd-password"].clear()
        self.assertEqual(self.admin.handle(self.peer,body)["error"],"changed")
        self.assertFalse(any(x[0]=="set" for x in self.calls))

    def test_invalid(self):
        for change in (dict(ip="192.0.2.0/24"),dict(ip="*"),dict(jail="all"),dict(ip="::1%eth0")):
            with self.assertRaises(ValueError):
                self.admin.handle(self.peer,dict(action="prepare",**self.target) | change)
        self.assertEqual(self.calls,[])

    def test_no_audit_no_change(self):
        body = self.prepare()
        self.db.execute("PRAGMA query_only=ON")
        with self.assertRaises(sqlite3.Error):
            self.admin.handle(self.peer,body)
        self.assertFalse(any(x[0]=="set" for x in self.calls))

    def test_uncertain(self):
        body = self.prepare()
        self.admin.run = lambda *args: self.ip if args[0]=="get" else "1"
        self.assertEqual(self.admin.handle(self.peer,body)["error"], "unknown")

    def test_bound(self):
        self.data["sshd"] = ["192.0.2."+str(i) for i in range(1,15)]
        self.assertEqual(len(self.admin.handle(self.peer,dict(action="list",page=1))["rows"]),6)
        for _ in range(10003):
            self.admin.record(self.peer,"sshd",self.ip,"started")
        self.assertEqual(self.db.execute("SELECT count(*) FROM audit").fetchone()[0],10000)
