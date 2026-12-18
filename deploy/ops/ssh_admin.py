"""Single-worker, socket-activated SSH administration. Only Caddy can connect."""
import ipaddress
import json
import os
import secrets
import socket
import socketserver
import sqlite3
import subprocess
import time
from http.server import BaseHTTPRequestHandler

JAILS = ("sshd", "sshd-password")
PATH = "/v8/management/extensions/insights/security/ssh"


def f2b(*args):
    return subprocess.run(["/usr/bin/fail2ban-client", *args], check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          timeout=4, text=True).stdout.strip()


def address(value):
    if not isinstance(value, str) or "%" in value:
        raise ValueError()
    return str(ipaddress.ip_address(value))


class Control:
    def __init__(self, db, run=f2b):
        self.db = db
        self.run = run
        self.pending = {}
        db.execute("PRAGMA max_page_count=4096")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("""CREATE TABLE IF NOT EXISTS audit(
            id INTEGER PRIMARY KEY, ts INTEGER, peer TEXT, jail TEXT, ip TEXT, result TEXT)""")

    def banned(self, jail):
        return [address(ip) for ip in self.run("get", jail, "banip").split()]

    def record(self, peer, jail, ip, result):
        with self.db:
            self.db.execute("INSERT INTO audit VALUES(NULL,?,?,?,?,?)",
                            (int(time.time()), peer, jail, ip, result))
            self.db.execute("DELETE FROM audit WHERE id <= (SELECT max(id)-10000 FROM audit)")

    def handle(self, peer, body):
        peer = address(peer)
        if not isinstance(body, dict):
            raise ValueError()
        action = body.get("action")
        if action == "list":
            page = body.get("page", 0)
            if type(page) is not int or not 0 <= page <= 100000:
                raise ValueError()
            rows = [{"jail": jail, "ip": ip} for jail in JAILS for ip in sorted(self.banned(jail))]
            audit = self.db.execute("SELECT ts,peer,jail,ip,result FROM audit ORDER BY id DESC LIMIT 20")
            return dict(rows=rows[page*10:page*10+10], total=len(rows), page=page,
                        audit=[dict(ts=t, peer=p, jail=j, ip=i, result=r) for t,p,j,i,r in audit])
        jail = body.get("jail")
        ip = address(body.get("ip"))
        if jail not in JAILS or ip != body["ip"]:
            raise ValueError()
        now = time.monotonic()
        self.pending = {k:v for k,v in self.pending.items() if v[0] > now}
        if action == "prepare":
            if ip not in self.banned(jail):
                return {"error": "changed"}
            if len(self.pending) >= 64:
                return {"error": "busy"}
            token = secrets.token_urlsafe(32)
            self.pending[token] = (now+60, peer, jail, ip)
            return {"token": token}
        if action != "release" or not isinstance(body.get("token"), str):
            raise ValueError()
        item = self.pending.pop(body["token"], None)
        if not item or item[1:] != (peer, jail, ip) or body.get("confirm") != ip:
            self.record(peer, jail, ip, "rejected")
            return {"error": "rejected"}
        if ip not in self.banned(jail):
            self.record(peer, jail, ip, "changed")
            return {"error": "changed"}
        # Commit intent before mutation. Missing outcome means verification is required.
        self.record(peer, jail, ip, "started")
        try:
            count = self.run("set", jail, "unbanip", ip)
            result = "released" if count == "1" and ip not in self.banned(jail) else "unknown"
        except (OSError, ValueError, subprocess.SubprocessError):
            result = "unknown"
        self.record(peer, jail, ip, result)
        return {"released": True} if result == "released" else {"error": result}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def setup(self):
        self.request.settimeout(5)
        super().setup()

    def do_POST(self):
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if (self.path != PATH or self.headers.get("Transfer-Encoding") or
                    self.headers.get("Origin") or self.headers.get_content_type() != "application/json"
                    or not 0 < size <= 1024 or len(self.headers.get_all("X-CPA-Peer", [])) != 1):
                raise ValueError()
            obj = self.server.control.handle(self.headers["X-CPA-Peer"], json.loads(self.rfile.read(size)))
            code = 409 if "error" in obj else 200
        except (ValueError, TypeError):
            obj, code = {"error": "invalid"}, 400
        except (OSError, sqlite3.Error, subprocess.SubprocessError):
            obj, code = {"error": "unavailable"}, 503
        raw = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


if __name__ == "__main__":
    if os.environ.get("LISTEN_PID") != str(os.getpid()) or os.environ.get("LISTEN_FDS") != "1":
        raise SystemExit("Requires systemd socket activation")
    sock = socket.socket(fileno=3)
    if sock.family != socket.AF_UNIX or sock.getsockname() != "/run/cpa-ssh-admin/control.sock":
        raise SystemExit("Unexpected socket")
    with socketserver.UnixStreamServer("", Handler, bind_and_activate=False) as server:
        server.socket.close()
        server.socket = sock
        server.control = Control(sqlite3.connect("/var/lib/cpa-ssh-admin/audit.sqlite"))
        server.serve_forever()
