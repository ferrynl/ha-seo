"""Read-only Linux CPU metrics; /proc may reflect the host rather than the container."""
from pathlib import Path
import math


def _read(root, name):
    try:
        return (Path(root) / name).read_text()
    except OSError:
        return ""


def cpu_counters(root="/proc"):
    result = {}
    for line in _read(root, "stat").splitlines():
        fields = line.split()
        if not fields or not (fields[0] == "cpu" or
                              fields[0].startswith("cpu") and fields[0][3:].isdigit()):
            continue
        try:
            values = [int(x) for x in fields[1:9]]
            if len(values) < 4 or min(values) < 0:
                continue
            result[fields[0]] = (sum(values), values[3] + (values[4] if len(values) > 4 else 0))
        except ValueError:
            continue
    return result


def cpu_usage(previous, current):
    result = {}
    for key, (total, idle) in current.items():
        old = previous.get(key)
        delta = total - old[0] if old else 0
        idle_delta = idle - old[1] if old else -1
        result[key] = round(100 * (delta - idle_delta) / delta, 2) if delta > 0 and 0 <= idle_delta <= delta else None
    return result


def cpu_snapshot(previous=None, root="/proc"):
    """Nonblocking snapshot. Caller retains counters and samples at a bounded interval."""
    current = cpu_counters(root)
    usage = cpu_usage(previous or {}, current)
    load = None
    try:
        values = [float(x) for x in _read(root, "loadavg").split()[:3]]
        if len(values) == 3 and all(math.isfinite(x) and x >= 0 for x in values):
            load = dict(zip(("1m", "5m", "15m"), values))
    except ValueError:
        pass
    pressure = {}
    for line in _read(root, "pressure/cpu").splitlines():
        fields = line.split()
        if not fields or fields[0] not in ("some", "full"):
            continue
        try:
            values = {k: float(v) for k, v in (x.split("=", 1) for x in fields[1:]) if k in ("avg10", "avg60", "avg300")}
            pressure[fields[0]] = {k: v for k, v in values.items() if math.isfinite(v) and 0 <= v <= 100}
        except ValueError:
            continue
    return {"scope": "procfs-visible CPU; not container CPU quota",
            "utilization_percent": usage.get("cpu"),
            "cores": {k: v for k, v in usage.items() if k != "cpu"},
            "visible_cpu_count": sum(k != "cpu" for k in current) or None,
            "load_average": load, "pressure_percent": pressure or None}, current
