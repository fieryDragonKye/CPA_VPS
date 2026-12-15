import hashlib
import hmac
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


def active_management_hash():
    global config_revision, management_hash, last_success
    with config_lock:
        file_info = CPA_CONFIG.stat()
        current_revision = (file_info.st_ino, file_info.st_mtime_ns, file_info.st_size)
        if current_revision != config_revision:
            with CPA_CONFIG.open(encoding="utf-8") as source:
                config = yaml.safe_load(source)
            value = config["management"]["secret-key"].encode("ascii")
            if len(value) != 60 or not value.startswith((b"$2a$", b"$2b$", b"$2y$")):
                raise ValueError("unexpected management credential format")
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


class ManagementAuthHandler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(5)
        super().setup()

    def do_GET(self):
        if self.path != "/verify":
            self.send_error(404)
            return
        authorization = self.headers.get("Authorization", "")
        scheme, _, bearer = authorization.partition(" ")
        provided = bearer if scheme.lower() == "bearer" else authorization
        if not provided:
            provided = self.headers.get("X-Management-Key", "")
        try:
            status = verify_management_key(provided)
        except (OSError, ValueError, TypeError, KeyError, yaml.YAMLError):
            status = 503
        body = {
            401: b'{"error":"invalid or missing management key"}',
            429: b'{"error":"management authentication busy"}',
            503: b'{"error":"management authentication unavailable"}',
        }.get(status, b"")
        self.send_response_only(status)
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
