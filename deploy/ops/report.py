"""Read locally retained samples without touching CPA or its usage queue."""
import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
from time import time


def summarize(folder, hours):
    cutoff = time() - hours * 3600
    count = invalid = restarts = gaps = boots = kills = 0
    cpu, alerts, peaks = [], {}, {}
    available, free, swapped, removed = math.inf, math.inf, 0, 0
    previous = None
    first_day = datetime.fromtimestamp(cutoff, timezone.utc).date().isoformat()
    for file in sorted(folder.glob("????-??-??.jsonl")):
        if file.stem < first_day:
            continue
        with file.open() as lines:
            for line in lines:
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    invalid += 1
                    continue
                if row["ts"] < cutoff:
                    continue
                if not count:
                    start = row["ts"]
                count += 1
                if previous:
                    gaps += row["ts"] - previous["ts"] > 190
                    boot = row["boot"] != previous["boot"]
                    boots += boot
                    kills += max(0, row["oom"] - (0 if boot else previous["oom"]))
                    for name, c in row["containers"].items():
                        prior = previous["containers"].get(name)
                        if prior and not boot:
                            restarts += max(0, c["restart"] - prior["restart"])
                if row["cpu"] is not None:
                    cpu.append(row["cpu"])
                for name, c in row["containers"].items():
                    peaks[name] = max(peaks.get(name, 0), c["peak"])
                for alert in row["alerts"]:
                    alerts[alert] = alerts.get(alert, 0) + 1
                available = min(available, row["available"])
                free = min(free, row["free"])
                swapped = max(swapped, row["swap"])
                removed += row["removed"]
                previous = row
    if not count:
        raise SystemExit("No samples in selected window")
    iso = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat()
    return dict(start=iso(start), end=iso(previous["ts"]), samples=count,
                last_age_seconds=int(time())-previous["ts"], gaps_over_190s=gaps,
                malformed_lines_in_retention=invalid, boot_changes=boots,
                host_oom_kill_delta=kills, observed_restart_counter_increases=restarts,
                cpu_interval_p95_pct=sorted(cpu)[math.ceil(.95*len(cpu))-1] if cpu else None,
                min_available_mib=available, max_swap_mib=swapped, min_free_mib=free,
                cgroup_lifetime_peaks_mib={k: round(v/1048576, 1) for k,v in peaks.items()},
                reclaimed_bytes=removed, alert_samples=alerts, latest_sizes_bytes=previous["sizes"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--hours", type=int, default=24)
    args = parser.parse_args()
    print(json.dumps(summarize(Path("/var/lib/cpa-resource-watch"), args.hours), indent=2))
