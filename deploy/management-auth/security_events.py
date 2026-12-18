"""Isolated Linux receiver. No HTTP server, CPA config or usage-queue access."""
import hashlib
import hmac
import ipaddress
import os
from pathlib import Path
import signal
import socket
import sqlite3
import struct
import time

STATE = Path("/var/lib/cpa-security")
CHANNEL = "/run/cpa-security-events.sock"
MIB = 1024**2
KINDS = frozenset("""
admin_missing admin_verified admin_invalid admin_busy admin_error admin_limit admin_blocked
api_missing api_match api_mismatch api_error api_limit api_blocked
""".split())
CREDS = struct.Struct("3i")
HEADER = struct.Struct("!16sI")


def decode(data, secret):
    if len(data) not in (HEADER.size + 4, HEADER.size + 16):
        raise ValueError("event length")
    raw, wait = HEADER.unpack_from(data)
    kind = raw.rstrip(b"\0").decode("ascii")
    limited = kind.endswith(("_limit", "_blocked"))
    if kind not in KINDS or wait > 86401 or limited != bool(wait):
        raise ValueError("event fields")
    address = ipaddress.ip_address(data[HEADER.size:])
    if address.version == 6 and address.ipv4_mapped:
        address = address.ipv4_mapped
    tag = hmac.digest(secret, address.packed, hashlib.sha256)[:16]
    return kind, tag, wait


def receive(channel, secret, uid=10001):
    data, ancillary, flags, _ = channel.recvmsg(64, socket.CMSG_SPACE(CREDS.size))
    if flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC):
        return None
    if not any(level == socket.SOL_SOCKET and kind == socket.SCM_CREDENTIALS
               and len(blob) == CREDS.size and CREDS.unpack(blob)[1] == uid
               for level, kind, blob in ancillary):
        return None
    try:
        return decode(data, secret)
    except ValueError:
        return None


def identity(folder):
    key = folder / "source.key"
    if not key.exists():
        if (folder / "security.sqlite").exists():
            raise RuntimeError("missing source identity key")
        with key.open("xb") as f:
            f.write(os.urandom(32))
    value = key.read_bytes()
    if len(value) != 32:
        raise RuntimeError("invalid source identity key")
    return value


class History:
    def __init__(self, folder, budget=512*MIB):
        self.folder = folder
        self.db = sqlite3.connect(folder / "security.sqlite", timeout=.25)
        self.db.execute("PRAGMA journal_mode=DELETE")
        self.db.execute("PRAGMA cache_size=-2048")
        self.db.execute("PRAGMA temp_store=MEMORY")
        page = self.db.execute("PRAGMA page_size").fetchone()[0]
        # Reserve space for rollback journal and service metadata.
        self.limit = budget * 15 // 16 // page
        self.db.execute(f"PRAGMA max_page_count={self.limit}")
        self.db.execute("""CREATE TABLE IF NOT EXISTS events(
            minute INTEGER NOT NULL, kind TEXT NOT NULL, source BLOB NOT NULL,
            first_at INTEGER NOT NULL, last_at INTEGER NOT NULL,
            hits INTEGER NOT NULL, retry_until INTEGER,
            PRIMARY KEY(minute,kind,source)) WITHOUT ROWID""")

    def used(self):
        return (self.db.execute("PRAGMA page_count").fetchone()[0]
                - self.db.execute("PRAGMA freelist_count").fetchone()[0])

    def write(self, rows):
        # Reuse free pages. Never vacuum or scan all history on the write path.
        if self.used() >= self.limit * .95:
            with self.db:
                self.db.execute("""DELETE FROM events WHERE (minute,kind,source) IN (
                    SELECT minute,kind,source FROM events
                    ORDER BY minute,kind,source LIMIT 1024)""")
        with self.db:
            self.db.executemany("""INSERT INTO events VALUES(?,?,?,?,?,1,?)
                ON CONFLICT(minute,kind,source) DO UPDATE SET
                hits=hits+1, first_at=min(first_at,excluded.first_at),
                last_at=max(last_at,excluded.last_at),
                retry_until=CASE WHEN excluded.last_at>=last_at
                                 THEN excluded.retry_until ELSE retry_until END""",
                ((ts//60*60, kind, tag, ts, ts, ts+wait if wait else None)
                 for ts, kind, tag, wait in rows))


def flush(history, batch):
    disk = os.statvfs(history.folder)
    if disk.f_bavail * disk.f_frsize < 1024*MIB:
        raise OSError("low disk space")
    history.write(batch)


def collect(channel, folder, stopping, uid=10001):
    secret = identity(folder)
    history = History(folder)
    channel.settimeout(1)
    batch = []
    next_flush = next_notice = 0
    lost = 0
    try:
        while True:
            done = stopping()
            if not done:
                try:
                    event = receive(channel, secret, uid)
                    if event:
                        batch.append((int(time.time()), *event))
                except socket.timeout:
                    pass
            now = time.monotonic()
            if batch and (len(batch) >= 128 or now >= next_flush or done):
                try:
                    flush(history, batch)
                except (sqlite3.Error, OSError):
                    lost += len(batch)
                    if now >= next_notice:
                        print(f"<4>security storage unavailable; dropped={lost}", flush=True)
                        next_notice = now + 60
                batch.clear()
                next_flush = now + 1
            if done:
                break
    finally:
        history.db.close()


if __name__ == "__main__":
    if os.getenv("LISTEN_PID") != str(os.getpid()) or os.getenv("LISTEN_FDS") != "1":
        raise SystemExit("expected one systemd listener")
    os.umask(0o077)
    stopped = False

    def stop(*_):
        global stopped
        stopped = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    with socket.socket(fileno=3) as sock:
        if sock.getsockname() != CHANNEL or not sock.getsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED):
            raise SystemExit("invalid security socket")
        collect(sock, STATE, lambda: stopped)
