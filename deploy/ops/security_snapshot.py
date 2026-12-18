"""Produce a bounded aggregate for the read-only dashboard. No raw event export."""
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import time

RESOURCES = Path("/var/lib/cpa-resource-watch")
DATABASE = Path("/var/lib/cpa-security/security.sqlite")
OUTPUT = Path("/var/lib/cpa-overview")
SERVICES = {
    "CPA": "cpa-personal-ssh-cpa-1", "Insights": "cpa-personal-ssh-insights-1",
    "Gateway": "cpa-personal-ssh-gateway-1", "Network": "cpa-personal-ssh-network-owner-1",
    "HTTPS": "cpa-public-https",
}


KINDS = frozenset("""
admin_missing admin_verified admin_invalid admin_busy admin_error admin_limit admin_blocked
api_missing api_match api_mismatch api_error api_limit api_blocked
""".split())


def recent(db, now):
    # Bound work independently of the database retention period. No stored tag
    # leaves the host. A second digest gives the dashboard its own short label.
    rows = db.execute("""SELECT kind,source,last_at,hits,retry_until FROM events
        WHERE minute BETWEEN ? AND ? ORDER BY minute DESC,kind DESC,source DESC
        LIMIT 4097""", (now//60*60-86340, now)).fetchall()
    groups = {k: [] for k in ("access", "anomalies", "limits", "api")}
    for kind, tag, last, hits, retry in sorted(rows[:4096], key=lambda r: r[2], reverse=True):
        if kind not in KINDS or not isinstance(tag, bytes) or len(tag) != 16:
            continue
        entry = {"kind": kind, "source": hashlib.sha256(b"dashboard-v1"+tag).hexdigest()[:12],
                 "ts": int(last), "hits": int(hits), "retry": int(retry) if retry else None}
        targets = ["access"]
        if kind.startswith("api_"):
            targets.append("api")
        if kind.endswith(("_invalid", "_mismatch", "_limit", "_blocked", "_busy", "_error")):
            targets.append("anomalies")
        if kind.endswith(("_limit", "_blocked")):
            targets.append("limits")
        for name in targets:
            if len(groups[name]) < 80:
                groups[name].append(entry)
    groups["truncated"] = len(rows) > 4096
    return groups


def ssh_counts():
    # Fixed local queries only. Never include the IP list or accept user arguments.
    result = {}
    for jail in ("sshd", "sshd-password"):
        try:
            output = subprocess.run(["/usr/bin/fail2ban-client", "status", jail],
                                    capture_output=True, timeout=2, check=True).stdout
            match = re.search(rb"Currently banned:\s*(\d+)", output)
            result[jail] = int(match[1]) if match else None
        except (OSError, subprocess.SubprocessError):
            result[jail] = None
    return result


def security(db_path, now):
    with closing(sqlite3.connect(db_path.as_uri()+"?mode=ro", uri=True, timeout=.2)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA cache_size=-2048")
        db.execute("BEGIN")
        first = db.execute("SELECT min(minute) FROM events").fetchone()[0]
        counts = dict(db.execute("""SELECT kind,sum(hits) FROM events
            WHERE minute BETWEEN ? AND ? GROUP BY kind""", (now//60*60-86340, now)))
        history = recent(db, now)
    def total(*kinds):
        return sum(int(counts.get(k, 0)) for k in kinds)
    return dict(first=int(first) if first is not None else None,
                invalid=total("admin_invalid"), mismatch=total("api_mismatch"),
                limits=total("admin_limit", "api_limit"), blocked=total("admin_blocked", "api_blocked"),
                errors=total("admin_busy", "admin_error", "api_error"),
                matches=total("api_match"), missing=total("api_missing"), history=history)


def resources(folder, now):
    points = {}
    def add(row):
        ts = int(row["ts"])
        if now-86400 <= ts <= now:
            points[ts] = [ts, None if row["cpu"] is None else float(row["cpu"]),
                          int(row["available"]), float(row["disk"])]
    for t in (now-86400, now):
        path = folder / (datetime.fromtimestamp(t, timezone.utc).date().isoformat()+".jsonl")
        if not path.is_file():
            continue
        with path.open() as stream:
            for line in stream:
                try:
                    add(json.loads(line))
                except (KeyError, TypeError, ValueError):
                    continue
    row = json.loads((folder/"latest.json").read_text())
    add(row)
    services = {}
    warnings = []
    for name, key in SERVICES.items():
        item = row["containers"].get(key)
        services[name] = None if not item else item["health"] in ("healthy", "none")
        if key+":health-or-memory" in row["alerts"]:
            warnings.append(name)
    for key in ("api", "management"):
        item = row.get("auth", {}).get(key)
        services[key] = None if not item else item["state"] == "active"
    return dict(ts=int(row["ts"]), swap=int(row["swap"]), free=int(row["free"]),
                alerts=len(row["alerts"]), warnings=warnings, services=services,
                points=[points[k] for k in sorted(points)[-800:]])


def snapshot(now):
    result = {"version": 1, "generated": now, "ssh": ssh_counts()}
    for key, func, source in (("events", security, DATABASE), ("resources", resources, RESOURCES)):
        try:
            result[key] = func(source, now)
        except (sqlite3.Error, OSError, ValueError, KeyError, TypeError):
            result[key] = None
    result["collector"] = subprocess.run(
        ["systemctl", "is-active", "--quiet", "cpa-security-events.service"],
        timeout=3, check=False).returncode == 0
    return json.dumps(result, allow_nan=False, separators=(",", ":"))


if __name__ == "__main__":
    content = snapshot(int(time.time()))
    tmp = OUTPUT/"summary.next"
    with tmp.open("w", encoding="ascii") as stream:
        stream.write(content)
        os.fchown(stream.fileno(), 0, 10001)
        os.fchmod(stream.fileno(), 0o640)
    tmp.replace(OUTPUT/"summary.json")
