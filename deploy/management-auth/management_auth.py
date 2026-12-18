import hashlib
import hmac
from collections import OrderedDict, deque
from ipaddress import ip_address
from time import monotonic
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
import socket
import struct
import sys
from pathlib import Path
from threading import BoundedSemaphore, Lock

import yaml


CPA_CONFIG = Path("/srv/cpa-personal-ssh/config/config.yaml")
ROUTES = {18321: "/check-api", 18322: "/verify"}
EVENT_SOCKET = os.getenv("CPA_SECURITY_SOCKET")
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
        return self.record(peer, failed, clear)[0]

    def record(self, peer, failed=None, clear=False):
        """Return (wait seconds, started a new cooldown) under the same lock."""
        with self.lock:
            now = monotonic()
            if clear:
                self.entries.pop(peer, None)
                return 0, False
            times, until, level = self.entries.get(peer, (None, 0, 0))
            if until > now:
                return int(until - now) + 1, False
            if failed is None:
                return 0, False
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
            return (int(until - now) + 1, True) if until > now else (0, False)


management_failures = Failures(5, 600, (900, 3600, 86400))
api_failures = Failures(30, 300, (600, 3600, 86400), dedup=0)


def fingerprint_of(value):
    return hmac.digest(digest_key, value.encode("utf-8"), hashlib.sha256)


def active_credentials(route):
    global config_revision, management_hash, last_success, api_hashes
    with config_lock:
        file_info = CPA_CONFIG.stat()
        current_revision = (route, file_info.st_ino, file_info.st_mtime_ns, file_info.st_size)
        if current_revision != config_revision:
            with CPA_CONFIG.open(encoding="utf-8") as source:
                config = yaml.safe_load(source)
            if route == "/check-api":
                keys = config["access"]["api-keys"]
                if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
                    raise ValueError("unexpected API credential format")
                api_hashes = frozenset(fingerprint_of(k.strip()) for k in keys if k.strip())
            elif route == "/verify":
                value = config["management"]["secret-key"].encode("ascii")
                if len(value) != 60 or not value.startswith((b"$2a$", b"$2b$", b"$2y$")):
                    raise ValueError("unexpected management credential format")
                management_hash = value
            else:
                raise ValueError("unknown route")
            config_revision = current_revision
            last_success = None
        return management_hash if route == "/verify" else api_hashes


def verify_management_key(provided):
    import bcrypt
    global last_success
    candidate = provided.encode("utf-8")
    if not candidate or len(candidate) > 72:
        return 401

    active_hash = active_credentials("/verify")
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
        if active_credentials("/verify") != active_hash:
            return 503
        with config_lock:
            last_success = (active_hash, fingerprint)
        return 204
    finally:
        verification_slots.release()


def decide(path, headers, peer):
    authorization = headers.get("Authorization", "")
    scheme, _, bearer = authorization.partition(" ")
    provided = bearer if scheme.lower() == "bearer" else authorization
    if path == "/check-api":
        # Never grant access here. CPA still authenticates and scopes the original request.
        candidates = [v.strip() for v in (provided, headers.get("X-API-Key", ""),
                      headers.get("X-Goog-Api-Key", "")) if v.strip()]
        if not candidates:
            return 204, 0, "api_missing"
        current_keys = active_credentials("/check-api")
        fingerprints = [fingerprint_of(v) for v in candidates]
        if any(fp in current_keys for fp in fingerprints):
            return 204, 0, "api_match"
        wait, started = api_failures.record(peer, fingerprints[0])
        if wait:
            return 429, wait, "api_limit" if started else "api_blocked"
        return 204, 0, "api_mismatch"
    provided = provided or headers.get("X-Management-Key", "")
    if not provided:
        return 401, 0, "admin_missing"
    wait = management_failures.check(peer)
    if wait:
        return 429, wait, "admin_blocked"
    status = verify_management_key(provided)
    if status == 204:
        management_failures.check(peer, clear=True)
        return 204, 0, "admin_verified"
    elif status == 401:
        wait, started = management_failures.record(peer, fingerprint_of(provided))
        if wait:
            return 429, wait, "admin_limit" if started else "admin_blocked"
        return 401, 0, "admin_invalid"
    return status, 0, "admin_busy" if status == 429 else "admin_error"


def emit_event(address, kind, wait):
    # Local datagram only. No request data, key, path or username in the payload.
    payload = struct.pack("!16sI", kind.encode("ascii"), wait) + address.packed
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as channel:
        channel.setblocking(False)
        channel.sendto(payload, EVENT_SOCKET)


def check_request(path, headers):
    address = ip_address(headers["X-CPA-Peer"])
    try:
        status, wait, kind = decide(path, headers, str(address))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, ImportError, yaml.YAMLError):
        status, wait, kind = 503, 0, "api_error" if path == "/check-api" else "admin_error"
    if EVENT_SOCKET:
        try:
            emit_event(address, kind, wait)
        except Exception:
            # Best effort only. Even a broken collector cannot change a decision.
            pass
    return status, wait


class ManagementAuthHandler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(5)
        super().setup()

    def do_GET(self):
        if self.path != self.server.route:
            self.send_error(404)
            return
        wait = 0
        try:
            status, wait = check_request(self.path, self.headers)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, ImportError, yaml.YAMLError):
            status = 503
        body = {
            401: b'{"error":"invalid or missing management key"}',
            429: b'{"error":"too many authentication attempts"}' if wait else b'{"error":"authentication busy"}',
            503: b'{"error":"authentication unavailable"}',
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


class AuthServer(ThreadingHTTPServer):
    def __init__(self, listener, port):
        address = ("127.0.0.1", port)
        if listener.getsockname() != address or not listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN):
            raise RuntimeError("wrong activation socket")
        self.route = ROUTES[port]
        self.workers = BoundedSemaphore(24)
        super().__init__(address, ManagementAuthHandler, bind_and_activate=False)
        self.socket.close()
        self.socket = listener

    def process_request(self, request, client_address):
        if not self.workers.acquire(blocking=False):
            try:
                request.settimeout(0.1)
                request.sendall(b"HTTP/1.0 503 Busy\r\nContent-Length: 0\r\n\r\n")
            except OSError:
                pass
            finally:
                self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.workers.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.workers.release()

    def handle_error(self, request, client_address):
        # Never print headers or YAML parser excerpts.
        print("authentication request failed", file=sys.stderr)


if __name__ == "__main__":
    if os.getenv("LISTEN_PID") != str(os.getpid()) or os.getenv("LISTEN_FDS") != "1":
        raise SystemExit("expected one systemd listener")
    with AuthServer(socket.socket(fileno=3), int(sys.argv[1])) as server:
        server.serve_forever()
