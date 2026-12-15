import hashlib
import hmac
from collections import OrderedDict, deque
from ipaddress import ip_address
from time import monotonic
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
from threading import BoundedSemaphore, Lock

import bcrypt
import yaml


CPA_CONFIG = Path("/srv/cpa-personal-ssh/config/config.yaml")
config_lock = Lock()
verification_slots = BoundedSemaphore(2)
digest_key = os.urandom(32)
config_revision = None
management_hash = b""
last_success = None
api_hashes = frozenset()


class Failures:
    """Bounded, process-local history. No raw keys or persistent IP logs."""
    def __init__(self, limit, window, delays, capacity=2048, dedup=30):
        self.dedup = dedup
        self.limit, self.window, self.delays = limit, window, delays
        self.capacity = capacity
        self.entries = OrderedDict()
        self.lock = Lock()

    def check(self, peer, failed=None, clear=False):
        with self.lock:
            now = monotonic()
            if clear:
                self.entries.pop(peer, None)
                return 0
            times, until, level = self.entries.get(peer, (None, 0, 0))
            if until > now:
                return int(until - now) + 1
            if failed is None:
                return 0
            if times is None:
                times = deque()
            if now - until > 86400:
                level = 0
            while times and now - times[0][0] >= self.window:
                times.popleft()
            if not any(now - t < self.dedup and fp == failed for t, fp in times):
                times.append((now, failed))
            if len(times) >= self.limit:
                times.clear()
                until = now + self.delays[min(level, len(self.delays)-1)]
                level += 1
            self.entries[peer] = times, until, level
            self.entries.move_to_end(peer)
            if len(self.entries) > self.capacity:
                self.entries.popitem(last=False)
            return int(until - now) + 1 if until > now else 0


management_failures = Failures(5, 600, (900, 3600, 86400))
api_failures = Failures(30, 300, (600, 3600, 86400), dedup=0)


def fingerprint_of(value):
    return hmac.digest(digest_key, value.encode("utf-8"), hashlib.sha256)


def active_management_hash():
    global config_revision, management_hash, last_success, api_hashes
    with config_lock:
        file_info = CPA_CONFIG.stat()
        current_revision = (file_info.st_ino, file_info.st_mtime_ns, file_info.st_size)
        if current_revision != config_revision:
            with CPA_CONFIG.open(encoding="utf-8") as source:
                config = yaml.safe_load(source)
            value = config["management"]["secret-key"].encode("ascii")
            if len(value) != 60 or not value.startswith((b"$2a$", b"$2b$", b"$2y$")):
                raise ValueError("unexpected management credential format")
            api_hashes = frozenset(fingerprint_of(k.strip()) for k in
                                   config["access"]["api-keys"] if isinstance(k, str) and k.strip())
            management_hash = value
            config_revision = current_revision
            last_success = None
        return management_hash


def verify_management_key(provided):
    global last_success
    candidate = provided.encode("utf-8")
    if not candidate or len(candidate) > 72:
        return 401

    active_hash = active_management_hash()
    fingerprint = hmac.digest(digest_key, candidate, hashlib.sha256)
    with config_lock:
        if last_success and last_success[0] == active_hash:
            if hmac.compare_digest(fingerprint, last_success[1]):
                return 204
    if not verification_slots.acquire(blocking=False):
        return 429
    try:
        if not bcrypt.checkpw(candidate, active_hash):
            return 401
        with config_lock:
            last_success = (active_hash, fingerprint)
        return 204
    finally:
        verification_slots.release()


def check_request(path, headers):
    peer = str(ip_address(headers["X-CPA-Peer"]))
    authorization = headers.get("Authorization", "")
    scheme, _, bearer = authorization.partition(" ")
    provided = bearer if scheme.lower() == "bearer" else authorization
    if path == "/check-api":
        # Never grant access here. CPA still authenticates and scopes the original request.
        candidates = [v.strip() for v in (provided, headers.get("X-API-Key", ""),
                      headers.get("X-Goog-Api-Key", "")) if v.strip()]
        if not candidates:
            return 204, 0
        active_management_hash()
        fingerprints = [fingerprint_of(v) for v in candidates]
        if any(fp in api_hashes for fp in fingerprints):
            return 204, 0
        wait = api_failures.check(peer, fingerprints[0])
        return (429, wait) if wait else (204, 0)
    provided = provided or headers.get("X-Management-Key", "")
    if not provided:
        return 401, 0
    wait = management_failures.check(peer)
    if wait:
        return 429, wait
    status = verify_management_key(provided)
    if status == 204:
        management_failures.check(peer, clear=True)
    elif status == 401:
        wait = management_failures.check(peer, fingerprint_of(provided))
    return (429, wait) if wait else (status, 0)


class ManagementAuthHandler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(5)
        super().setup()

    def do_GET(self):
        if self.path not in ("/verify", "/check-api"):
            self.send_error(404)
            return
        wait = 0
        try:
            status, wait = check_request(self.path, self.headers)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, yaml.YAMLError):
            status = 503
        body = {
            401: b'{"error":"invalid or missing management key"}',
            429: b'{"error":"too many authentication attempts"}' if wait else b'{"error":"authentication busy"}',
            503: b'{"error":"management authentication unavailable"}',
        }.get(status, b"")
        self.send_response_only(status)
        if wait:
            self.send_header("Retry-After", str(wait))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def log_message(self, format, *args):
        pass


if __name__ == "__main__":
    active_management_hash()
    ThreadingHTTPServer(("127.0.0.1", 18320), ManagementAuthHandler).serve_forever()
