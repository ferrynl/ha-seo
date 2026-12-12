"""Allowlisted diagnostic export; never serialize arbitrary app state."""
from datetime import datetime, timezone

CHECK_KEYS = frozenset(("security_admins", "security_sessions",
                        "security_login_failures", "security_database_permissions",
                        "middleware_installed", "ingress_access", "direct_access",
                        "json_only", "health_loopback", "health_ingress_denied",
                        "credentials_permissions"))
STATUS = frozenset(("ok", "warning", "error", "unknown"))
CVE_FIELDS = ("id", "image", "severity", "package", "installed", "fixed")


def export_report(*, app, version, cves=None, local_checks=None):
    """The calling app must authorize the administrator before exporting."""
    local = None if local_checks is None else [
        {"key": item["key"], "status": item["status"] if item.get("status") in STATUS else "unknown"}
        for item in local_checks if item.get("key") in CHECK_KEYS
    ]
    scan = None
    if cves is not None:
        scan = {key: cves.get(key) for key in ("sha", "checked_at", "count", "raw_count", "fixable", "severity", "containers")}
        scan["items"] = [{key: row.get(key) for key in CVE_FIELDS} for row in cves["items"]]
    return {"schema_version": 1, "app": app, "app_version": version,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "local_checks": local, "cves": scan,
            "completeness": {"local": local is not None, "cves": scan is not None}}
