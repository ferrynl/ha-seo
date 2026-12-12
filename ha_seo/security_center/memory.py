"""Read-only, nonblocking memory and pressure diagnostics."""
from pathlib import Path
import math


def memory_snapshot(root="/proc"):
    root = Path(root)
    values = {}
    try:
        for line in (root / "meminfo").read_text().splitlines():
            key, _, raw = line.partition(":")
            if key not in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree"):
                continue
            fields = raw.split()
            if len(fields) == 2 and fields[1] == "kB":
                try:
                    value = int(fields[0])
                    if value >= 0:
                        values[key] = value * 1024
                except ValueError:
                    pass
    except OSError:
        pass

    def usage(total_key, free_key):
        total, free = values.get(total_key), values.get(free_key)
        if total is None or free is None or free > total:
            return dict(total_bytes=None, available_bytes=None, used_percent=None)
        return dict(total_bytes=total, available_bytes=free,
                    used_percent=round(100 * (total-free) / total, 2) if total else None)

    pressure = {}
    for resource in ("memory", "io"):
        result = {}
        try:
            lines = (root / "pressure" / resource).read_text().splitlines()
        except OSError:
            lines = []
        for line in lines:
            fields = line.split()
            if not fields or fields[0] not in ("some", "full"):
                continue
            try:
                row = {k: float(v) for k, v in (x.split("=", 1) for x in fields[1:]) if k in ("avg10", "avg60", "avg300")}
                result[fields[0]] = {k: v for k, v in row.items() if math.isfinite(v) and 0 <= v <= 100}
            except ValueError:
                continue
        pressure[resource] = result or None
    return dict(scope="procfs-visible memory; not container memory quota",
                ram=usage("MemTotal", "MemAvailable"), swap=usage("SwapTotal", "SwapFree"),
                pressure_percent=pressure)
