"""Two-minute local samples. Never read request bodies, keys or log contents."""
import datetime as dt
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import time

ROOT = Path("/srv/cpa-personal-ssh")
STATE = Path("/var/lib/cpa-resource-watch")
M = 1024**2
HISTORY_BYTES = 512*M
NAMES = ["cpa-personal-ssh-" + n + "-1" for n in
         ("cpa", "insights", "gateway", "network-owner")] + ["cpa-public-https"]
FMT = ("{{.Name}} {{.State.Pid}} {{.State.StartedAt}} {{.RestartCount}} "
       "{{.State.OOMKilled}} {{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}")
PART = re.compile(r"request-log-parts-[\w.-]+-\d+")
TMP = re.compile(r"(?:request-body|response-body|body|part|request|response)-\d+\.tmp")
ERROR = re.compile(r"error-[\w.-]+\.log")


def pairs(p):
    return {a[0].rstrip(":"): int(a[1]) for a in
            (line.split() for line in Path(p).read_text().splitlines()) if len(a) > 1}


def opened():
    result = set()
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            for fd in (proc / "fd").iterdir():
                try:
                    st = fd.stat()
                    result.add((st.st_dev, st.st_ino))
                except (FileNotFoundError, ProcessLookupError):
                    pass
        except (FileNotFoundError, ProcessLookupError):
            pass
    return result


def reclaim(folder, started, now, busy, apply=False, budget=50*M):
    """No recursive delete. Open directories without following links."""
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
    removed = 0
    errors = []
    parent = os.open(folder, flags)
    def remove(fd, name, original):
        nonlocal removed
        if (original.st_dev, original.st_ino) in busy or original.st_nlink != 1:
            return
        current = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if (current.st_ino, current.st_ctime_ns, current.st_size) != (
                original.st_ino, original.st_ctime_ns, original.st_size):
            return
        if apply:
            os.unlink(name, dir_fd=fd)
        removed += original.st_size

    def scan(fd, nested=False):
        with os.scandir(fd) as entries:
            for item in entries:
                name = item.name
                try:
                    st = item.stat(follow_symlinks=False)
                    if stat.S_ISDIR(st.st_mode) and not nested and PART.fullmatch(name):
                        sub = os.open(name, flags, dir_fd=fd)
                        try:
                            scan(sub, True)
                            empty = not os.listdir(sub)
                        finally:
                            os.close(sub)
                        if apply and empty and max(st.st_mtime, st.st_ctime) < min(started, now-86400):
                            os.rmdir(name, dir_fd=fd)
                    elif stat.S_ISREG(st.st_mode) and st.st_uid == 10001:
                        if TMP.fullmatch(name) and max(st.st_ctime, st.st_mtime) < min(started, now-86400):
                            remove(fd, name, st)
                        elif not nested and ERROR.fullmatch(name):
                            errors.append((st.st_mtime, name, st))
                except (FileNotFoundError, NotADirectoryError):
                    pass
    try:
        scan(parent)
        total = sum(s.st_size for _, _, s in errors)
        for modified, name, st in sorted(errors):
            if total <= budget:
                break
            if modified < now - 3600:
                before = removed
                remove(parent, name, st)
                total -= removed - before
    finally:
        os.close(parent)
    return removed


def size(folder):
    total = 0
    for base, _, files in os.walk(folder, followlinks=False):
        for name in files:
            try:
                st = (Path(base) / name).lstat()
                if stat.S_ISREG(st.st_mode):
                    total += st.st_size
            except FileNotFoundError:
                pass
    return total


def containers(old, alerts):
    data = {}
    started = 0
    try:
        run = subprocess.run(["/usr/bin/docker", "inspect", "--type", "container",
                          "--format", FMT, *NAMES], capture_output=True, text=True, timeout=12)
    except (OSError, subprocess.TimeoutExpired):
        alerts.add("docker-unavailable")
        return data, started
    for line in run.stdout.splitlines():
        name, pid, start, restart, killed, status, health = line.split()
        name = name.lstrip("/")
        if name not in NAMES or not pid.isdecimal() or pid == "0" or status != "running":
            continue
        try:
            group = Path("/proc", pid, "cgroup").read_text().split("0::", 1)[1].strip()
            if not re.fullmatch(r"/system.slice/docker-[a-f0-9]{64}\.scope", group):
                continue
            c = Path("/sys/fs/cgroup" + group)
            current, peak, cap, swap = [int((c / key).read_text()) for key in
                ("memory.current", "memory.peak", "memory.max", "memory.swap.current")]
            oom = pairs(c / "memory.events")["oom_kill"]
            cpu = pairs(c / "cpu.stat")["usage_usec"]
            start = int(dt.datetime.fromisoformat(start).timestamp())
        except (OSError, ValueError, IndexError, KeyError):
            continue
        previous = old.get(name, {})
        if health == "unhealthy" or current >= cap * .85:
            alerts.add(name + ":health-or-memory")
        if killed == "true" or oom > previous.get("oom", 0):
            alerts.add(name + ":oom")
        if int(restart) > previous.get("restart", 0) or start != previous.get("start", start):
            alerts.add(name + ":restart")
        if name == NAMES[0]:
            started = start
        data[name] = dict(mem=current, peak=peak, swap=swap, oom=oom, cpu=cpu,
                          start=start, restart=int(restart), health=health)
    if len(data) != len(NAMES):
        alerts.add("missing-container-or-metrics")
    return data, started


def save(sample):
    now = sample["ts"]
    day = dt.datetime.fromtimestamp(now, dt.timezone.utc).date()
    line = json.dumps(sample, separators=(",", ":")) + "\n"
    history = STATE / (str(day) + ".jsonl")
    files = []
    for f in STATE.glob("????-??-??.jsonl"):
        if not re.fullmatch(r"\d{4}-\d\d-\d\d\.jsonl", f.name):
            continue
        info = f.lstat()
        if stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
            files.append((f, info.st_size))
    total = sum(n for _, n in files)
    # Keep the latest snapshot even under disk pressure. Never evict a
    # newer file after a clock rollback, or unlink a file being written.
    if sample.get("disk", 0) < 90:
        for f, n in sorted(files):
            if total + len(line) <= HISTORY_BYTES or f.name >= history.name:
                break
            f.unlink()
            total -= n
        if total + len(line) <= HISTORY_BYTES and not history.is_symlink():
            with history.open("a", encoding="ascii") as f:
                f.write(line)
        else:
            print("<4>CPA history budget reached")
    tmp = STATE / "latest.new"
    tmp.write_text(line, encoding="ascii")
    tmp.replace(STATE / "latest.json")


def auth_health(old, alerts):
    if not Path("/etc/systemd/system/cpa-auth@.service").is_file():
        return {}
    data = {}
    for label, port in (("api", 18321), ("management", 18322)):
        try:
            result = subprocess.run(
                ["systemctl", "show", f"cpa-auth@{port}.service",
                 "-p", "ActiveState,NRestarts,MemoryCurrent,MainPID"],
                capture_output=True, text=True, timeout=2, check=True)
            props = dict(line.split("=", 1) for line in result.stdout.splitlines())
            current = data[label] = dict(state=props["ActiveState"], pid=int(props["MainPID"]),
                                         restarts=int(props["NRestarts"]), memory=props["MemoryCurrent"])
            if current["state"] != "active" or not current["pid"]:
                alerts.add("auth-" + label + "-unavailable")
            previous = old.get(label)
            if previous and (current["pid"] != previous["pid"] or current["restarts"] > previous["restarts"]):
                alerts.add("auth-" + label + "-restart")
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            alerts.add("auth-" + label + "-unknown")
    return data


def main():
    now = int(time.time())
    alerts = set()
    latest = STATE / "latest.json"
    try:
        old = json.loads(latest.read_text())
    except (OSError, ValueError):
        old = {}
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    if boot != old.get("boot", boot):
        alerts.add("boot-changed")
        old = {}
    if now - old.get("ts", now) > 190:
        alerts.add("sample-gap")
    mem = pairs("/proc/meminfo")
    disk = os.statvfs("/")
    avail = mem["MemAvailable"] // 1024
    swap = (mem["SwapTotal"]-mem["SwapFree"]) // 1024
    free = disk.f_bavail * disk.f_frsize // M
    percent = round(100*(disk.f_blocks-disk.f_bfree)/(disk.f_blocks-disk.f_bfree+disk.f_bavail), 1)
    oom = pairs("/proc/vmstat")["oom_kill"]
    if oom > old.get("oom", 0):
        alerts.add("host-oom")
    if avail < 300 or swap >= 512:
        alerts.add("memory-pressure")
    cpu = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
    total, idle = sum(cpu), sum(cpu[3:5])
    ticks = total - old.get("ticks", total)
    busy = round(100*(1-(idle-old["idle"])/ticks), 1) if ticks > 0 else None
    if busy is not None and busy >= 85:
        alerts.add("cpu-high")
    data, started = containers(old.get("containers", {}), alerts)
    auth = auth_health(old.get("auth", {}), alerts)
    folders = [ROOT/"config/logs", ROOT/"logs"]
    sizes = {}
    for label, folder, limit in (
        ("parts", folders[0], 512), ("logs", folders[1], 256),
        ("usage", ROOT/"insights", 1843), ("plugins", ROOT/"plugins", 256),
        ("backup", Path("/opt/cpa-personal/backups"), 2048),
        ("f2b", Path("/var/lib/fail2ban"), 64)):
        sizes[label] = size(folder)
        if sizes[label] >= limit*M:
            alerts.add(label+"-budget")
    for folder in folders:
        if not folder.is_dir():
            continue
        with os.scandir(folder) as entries:
            for entry in entries:
                try:
                    if not entry.is_file(follow_symlinks=False):
                        continue
                    value = entry.stat(follow_symlinks=False).st_size
                    if ERROR.fullmatch(entry.name):
                        sizes["errors"] = sizes.get("errors", 0) + value
                    elif entry.name == "main.log":
                        sizes["main"] = value
                    elif "trace" in entry.name or "transport" in entry.name:
                        sizes["trace"] = sizes.get("trace", 0) + value
                except FileNotFoundError:
                    pass
    for key, limit in [("errors", 256), ("trace", 50), ("main", 256)]:
        if sizes.get(key, 0) >= limit*M:
            alerts.add(key+"-budget")
    removed = 0
    if started and (now-old.get("cleanup", 0) >= 3600 or percent >= 70 or free < 5120
                    or sizes["parts"] >= 512*M or sizes["logs"] >= 256*M or sizes.get("errors", 0) >= 256*M):
        try:
            opened_files = opened()
            for folder in folders:
                if folder.is_dir():
                    removed += reclaim(folder, started, now, opened_files, True, (25 if percent >= 85 else 128)*M)
            old["cleanup"] = now
        except OSError:
            alerts.add("cleanup-skipped")
    if percent >= 70:
        alerts.add("disk-"+str(max(k for k in [70, 80, 85, 90] if percent >= k)))
    if free < 5120:
        alerts.add("disk-low-free")
    if set(old.get("alerts", [])) != alerts or (alerts and now-old.get("notice", 0) >= 3600):
        print(("<4>" if alerts else "<6>") + "CPA resources: " + (",".join(sorted(alerts)) or "recovered"))
        old["notice"] = now
    save(dict(ts=now, boot=boot, ticks=total, idle=idle, cpu=busy, available=avail,
              swap=swap, free=free, disk=percent, oom=oom, containers=data, sizes=sizes,
              removed=removed, auth=auth, cleanup=old.get("cleanup", 0), alerts=sorted(alerts),
              notice=old.get("notice", 0)))


if __name__ == "__main__":
    main()
