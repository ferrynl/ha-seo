"""Home Assistant Ingress server and local site storage."""
import argparse
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import stat
import subprocess
import sys
import threading
import time
from contextlib import closing
from datetime import date, datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import backlinks_provider
import search_console
from audit_report import compare_findings
from fetcher import normalize_url
from security_center import export_report
from search_data import GOOGLE_LINK_EXPORTS, import_rows, present_snapshot
from site_audit import DEFAULT_PAGE_LIMIT, PAGE_LIMITS

ROOT = Path(__file__).resolve().parent
VERSION = "0.5.1"
STATIC = {"/": "index.html", "/app.js": "app.js", "/search-data.js": "search-data.js", "/style.css": "style.css",
          "/search-console.js": "search-console.js", "/settings.js": "settings.js"}
AUDIT_SLOT = threading.Lock()
BACKLINK_SLOT = threading.Lock()
SEARCH_CONSOLE_SLOT = threading.Lock()
SUPERVISOR_IP = "172.30.32.2"


class Store:
    def __init__(self, path):
        self.path = path
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS sites (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                url TEXT NOT NULL UNIQUE,
                report TEXT
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS audit_history (
                id INTEGER PRIMARY KEY,
                site_id INTEGER NOT NULL REFERENCES sites(id),
                kind TEXT NOT NULL,
                checked_at TEXT,
                status TEXT,
                score INTEGER,
                report TEXT NOT NULL
            )""")
            db.execute("CREATE INDEX IF NOT EXISTS history_site ON audit_history(site_id, id DESC)")
            db.execute("""CREATE TABLE IF NOT EXISTS seo_snapshots (
                id INTEGER PRIMARY KEY,
                site_id INTEGER NOT NULL REFERENCES sites(id),
                kind TEXT NOT NULL,
                source TEXT NOT NULL,
                date TEXT NOT NULL,
                rows TEXT NOT NULL,
                UNIQUE(site_id, kind, source, date)
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS search_console_account (
                id INTEGER PRIMARY KEY CHECK(id = 1),
                credentials TEXT NOT NULL
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS search_console_reports (
                site_id INTEGER PRIMARY KEY REFERENCES sites(id),
                report TEXT NOT NULL
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS backlink_provider_account (
                id INTEGER PRIMARY KEY CHECK(id = 1),
                credentials TEXT NOT NULL
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS backlink_provider_reports (
                site_id INTEGER PRIMARY KEY REFERENCES sites(id),
                report TEXT NOT NULL
            )""")
            existing = db.execute("""SELECT id, report FROM sites WHERE report IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM audit_history WHERE site_id = sites.id AND kind = 'page'
            )""").fetchall()
            for row in existing:
                self.insert_history(db, row["id"], "page", json.loads(row["report"]))

    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        return db

    def sites(self):
        with closing(self.connect()) as db:
            return [
                {"id": row["id"], "name": row["name"], "url": row["url"],
                 "report": json.loads(row["report"]) if row["report"] else None}
                for row in db.execute("SELECT id, name, url, report FROM sites ORDER BY id")
            ]

    def add(self, name, url):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT COUNT(*) FROM sites").fetchone()[0] >= 100:
                raise ValueError("Je kunt maximaal 100 sites toevoegen.")
            return db.execute("INSERT INTO sites(name, url) VALUES(?, ?)", (name, url)).lastrowid

    def audit_url(self, site_id):
        with closing(self.connect()) as db:
            row = db.execute("SELECT url FROM sites WHERE id = ?", (site_id,)).fetchone()
            return row["url"] if row else None

    def search_console_credentials(self):
        with closing(self.connect()) as db:
            row = db.execute("SELECT credentials FROM search_console_account WHERE id = 1").fetchone()
            return json.loads(row["credentials"]) if row else None

    def set_search_console_credentials(self, credentials):
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM search_console_account")
            if credentials:
                db.execute("INSERT INTO search_console_account VALUES (1, ?)", (json.dumps(credentials),))
            # Reports may belong to a different Google account after reconnecting.
            db.execute("DELETE FROM search_console_reports")

    def get_search_console_report(self, site_id):
        with closing(self.connect()) as db:
            row = db.execute("SELECT report FROM search_console_reports WHERE site_id = ?", (site_id,)).fetchone()
            return json.loads(row["report"]) if row else None

    def save_search_console_report(self, site_id, report):
        with closing(self.connect()) as db, db:
            db.execute("""INSERT INTO search_console_reports VALUES (?, ?)
                       ON CONFLICT(site_id) DO UPDATE SET report = excluded.report""",
                       (site_id, json.dumps(report, ensure_ascii=False)))

    def backlink_credentials(self):
        with closing(self.connect()) as db:
            row = db.execute("SELECT credentials FROM backlink_provider_account WHERE id = 1").fetchone()
            credentials = json.loads(row["credentials"]) if row else {}
            return credentials if "key" in credentials else None

    def set_backlink_credentials(self, credentials):
        with closing(self.connect()) as db, db:
            if credentials is None:
                db.execute("DELETE FROM backlink_provider_account")
            else:
                db.execute("""INSERT INTO backlink_provider_account VALUES (1, ?)
                              ON CONFLICT(id) DO UPDATE SET credentials = excluded.credentials""",
                           (json.dumps(credentials),))

    def backlink_report(self, site_id):
        with closing(self.connect()) as db:
            row = db.execute("SELECT report FROM backlink_provider_reports WHERE site_id = ?", (site_id,)).fetchone()
            return json.loads(row["report"]) if row else None

    def save_backlink_report(self, site_id, report):
        with closing(self.connect()) as db, db:
            db.execute("""INSERT INTO backlink_provider_reports VALUES (?, ?)
                          ON CONFLICT(site_id) DO UPDATE SET report = excluded.report""",
                       (site_id, json.dumps(report, ensure_ascii=False)))

    def save_snapshot(self, site_id, kind, source, day, rows):
        with closing(self.connect()) as db, db:
            db.execute("""INSERT INTO seo_snapshots(site_id, kind, source, date, rows) VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(site_id, kind, source, date) DO UPDATE SET rows = excluded.rows""",
                       (site_id, kind, source, day, json.dumps(rows, ensure_ascii=False)))
            db.execute("""DELETE FROM seo_snapshots WHERE site_id = ? AND kind = ? AND id NOT IN (
                SELECT id FROM seo_snapshots WHERE site_id = ? AND kind = ? ORDER BY date DESC, id DESC LIMIT 10
            )""", (site_id, kind, site_id, kind))

    def snapshot_sources(self, site_id, kind):
        with closing(self.connect()) as db:
            return [row[0] for row in db.execute(
                "SELECT DISTINCT source FROM seo_snapshots WHERE site_id = ? AND kind = ? ORDER BY source",
                (site_id, kind))]

    def snapshots(self, site_id, kind, source=None):
        with closing(self.connect()) as db:
            rows = db.execute("""SELECT source, date, rows FROM seo_snapshots
                WHERE site_id = ? AND kind = ? AND
                source = COALESCE(?, (SELECT source FROM seo_snapshots WHERE site_id = ? AND kind = ?
                                     ORDER BY date DESC, id DESC LIMIT 1))
                ORDER BY date DESC, id DESC LIMIT 2""", (site_id, kind, source, site_id, kind)).fetchall()
        if not rows:
            return None
        current = dict(rows[0])
        previous = dict(rows[1]) if len(rows) > 1 else None
        current["rows"] = json.loads(current["rows"])
        if previous:
            previous["rows"] = json.loads(previous["rows"])
        return present_snapshot(kind, current, previous)

    def history(self, site_id):
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute(
                "SELECT id, kind, checked_at, status, score FROM audit_history "
                "WHERE site_id = ? ORDER BY id DESC LIMIT 40", (site_id,)
            )]

    def history_report(self, site_id, audit_id):
        with closing(self.connect()) as db:
            row = db.execute("SELECT kind, report FROM audit_history WHERE id = ? AND site_id = ?",
                             (audit_id, site_id)).fetchone()
            if row is None:
                return None
            report = {**json.loads(row["report"]), "kind": row["kind"]}
            if row["kind"] == "site" and "issue_groups" in report:
                older = db.execute("""SELECT report FROM audit_history WHERE site_id = ? AND kind = 'site'
                    AND id < ? ORDER BY id DESC LIMIT 20""", (site_id, audit_id))
                for entry in older:
                    previous = json.loads(entry["report"])
                    if previous.get("limit") == report.get("limit") and "issue_groups" in previous:
                        report["comparison"] = compare_findings(report, previous)
                        break
        return report

    @staticmethod
    def insert_history(db, site_id, kind, report):
        db.execute("""INSERT INTO audit_history(site_id, kind, checked_at, status, score, report)
                    VALUES (?, ?, ?, ?, ?, ?)""",
                   (site_id, kind, report.get("checked_at"), report.get("status"), report.get("score"),
                    json.dumps(report)))

    def save_report(self, site_id, report, kind="page"):
        with closing(self.connect()) as db, db:
            self.insert_history(db, site_id, kind, report)
            if kind == "page":
                db.execute("UPDATE sites SET report = ? WHERE id = ?", (json.dumps(report), site_id))
            db.execute("""DELETE FROM audit_history WHERE site_id = ? AND kind = ? AND id NOT IN (
                SELECT id FROM audit_history WHERE site_id = ? AND kind = ? ORDER BY id DESC LIMIT 20
            )""", (site_id, kind, site_id, kind))


def run_audit(url, kind="page", page_limit=DEFAULT_PAGE_LIMIT):
    technical = kind == "site"
    timeout = {12: 40, 25: 60, 50: 85}[page_limit] if technical else 24
    script = "site_audit.py" if technical else "audit.py"
    args = [sys.executable, str(ROOT / script), url]
    if technical:
        args.append(str(page_limit))
    try:
        # A separate worker enforces a total deadline even when DNS or the peer stalls.
        result = subprocess.run(
            args, capture_output=True, encoding="utf-8", timeout=timeout,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            check=True,
        )
        return json.loads(result.stdout)
    except subprocess.TimeoutExpired:
        message = f"De audit overschreed de tijdslimiet van {timeout} seconden."
    except (subprocess.CalledProcessError, ValueError):
        message = "De audit kon niet worden afgerond."
    return {
        "url": url, "kind": kind, "checked_at": datetime.now(timezone.utc).isoformat(),
        "status": "incomplete", "score": None, "checks": [
            {"key": "http", "title": "Bereikbaarheid", "status": "error", "detail": message}
        ],
    }


class Server(ThreadingHTTPServer):
    def __init__(self, address, store, allowed_peer, dev):
        self.store = store
        self.allowed_peer = allowed_peer
        self.dev = dev
        self.active_site = None
        self.failed_site = None
        self.active_backlink_site = None
        self.backlink_errors = {}
        super().__init__(address, Handler)

    def verify_request(self, request, client_address):
        return client_address[0] == self.allowed_peer

    def get_request(self):
        request, address = super().get_request()
        request.settimeout(10)
        return request, address


class Handler(BaseHTTPRequestHandler):
    def log_request(self, code="-", size="-"):
        # Ingress paths may contain session-specific identifiers.
        return

    def send_body(self, status, content, mime, *, app_page=False):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin" if app_page else "no-referrer")
        csp = "default-src 'self'; base-uri 'none'; form-action 'none'; object-src 'none'; frame-ancestors 'self'"
        if app_page:
            google_gsi = "https://accounts.google.com/gsi/"
            csp += (f"; script-src 'self' {google_gsi}client; connect-src 'self' {google_gsi}"
                    f"; frame-src {google_gsi}; style-src 'self' {google_gsi}style")
        self.send_header("Content-Security-Policy", csp)
        self.end_headers()
        self.wfile.write(content)

    def json(self, status, payload):
        self.send_body(status, json.dumps(payload).encode("utf-8"), "application/json; charset=utf-8")

    def security_report(self):
        private_db = os.name == "posix" and not stat.S_IMODE(self.server.store.path.stat().st_mode) & 0o077
        return export_report(app="HA SEO", version=VERSION, local_checks=[
            {"key": "ingress_access", "status": "unknown" if self.server.dev else "ok"},
            {"key": "direct_access", "status": "ok"},
            {"key": "json_only", "status": "ok"},
            {"key": "security_database_permissions", "status": "ok" if private_db else "unknown"},
        ])

    def do_GET(self):
        location = urlsplit(self.path)
        path = location.path
        if path in STATIC:
            file = ROOT / "static" / STATIC[path]
            mime = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
            content = file.read_bytes()
            if path == "/":
                content = content.replace(b"{{version}}", VERSION.encode("ascii"))
            self.send_body(HTTPStatus.OK, content, mime + "; charset=utf-8", app_page=path == "/")
        elif path == "/api/sites":
            self.json(HTTPStatus.OK, {"sites": self.server.store.sites()})
        elif path == "/api/backlinks":
            self.get_backlinks(parse_qs(location.query))
        elif path == "/api/history":
            self.get_history(parse_qs(location.query))
        elif path == "/api/data":
            query = parse_qs(location.query)
            self.get_snapshot(query)
        elif path == "/api/search-console":
            self.get_search_console(parse_qs(location.query))
        elif path == "/api/security":
            self.json(HTTPStatus.OK, self.security_report())
        else:
            self.json(HTTPStatus.NOT_FOUND, {"error": "Pagina niet gevonden."})

    def get_backlinks(self, query):
        store = self.server.store
        try:
            site_id = int(query.get("site_id", ["0"])[0])
            if not 0 <= site_id < 2**63:
                raise ValueError
        except ValueError:
            self.json(HTTPStatus.BAD_REQUEST, {"error": "Selecteer een geldige site."})
            return
        running = self.server.active_backlink_site == site_id
        error = self.server.backlink_errors.get(site_id)
        # Poll status without retransmitting a previously saved backlink report.
        report = None if running or "status_only" in query or not site_id else store.backlink_report(site_id)
        self.json(HTTPStatus.OK, {"configured": store.backlink_credentials() is not None, "running": running,
                                  "last_error": error, "report": report})

    def get_search_console(self, query):
        store = self.server.store
        try:
            site_id = int(query.get("site_id", ["0"])[0])
            if not 0 <= site_id < 2**63:
                raise ValueError
        except ValueError:
            self.json(HTTPStatus.BAD_REQUEST, {"error": "Selecteer een geldige site."})
            return
        self.json(HTTPStatus.OK, {"connected": store.search_console_credentials() is not None,
                                  "report": store.get_search_console_report(site_id)})

    def get_history(self, query):
        try:
            site_id = int(query.get("site_id", ["0"])[0])
            audit_id = int(query.get("audit_id", ["0"])[0])
            if not (1 <= site_id < 2**63 and 0 <= audit_id < 2**63):
                raise ValueError
        except ValueError:
            self.json(HTTPStatus.BAD_REQUEST, {"error": "Ongeldige site of audit."})
            return
        store = self.server.store
        if audit_id:
            report = store.history_report(site_id, audit_id)
            if report is None:
                self.json(HTTPStatus.NOT_FOUND, {"error": "Audit niet gevonden."})
            else:
                self.json(HTTPStatus.OK, report)
            return
        running = getattr(self.server, "active_site", None) == site_id
        history = store.history(site_id)
        self.json(HTTPStatus.OK, {"history": history, "running": running,
                                  "failed": getattr(self.server, "failed_site", None) == site_id})

    def get_snapshot(self, query):
        try:
            site_id = int(query.get("site_id", ["0"])[0])
            kind = query.get("kind", [""])[0]
            if not (1 <= site_id < 2**63) or kind not in ("keywords", "backlinks"):
                raise ValueError
        except ValueError:
            self.json(HTTPStatus.BAD_REQUEST, {"error": "Selecteer een site en een rapport."})
            return
        store = self.server.store
        source = query.get("source", [None])[0]
        self.json(HTTPStatus.OK, {"snapshot": store.snapshots(site_id, kind, source),
                                  "sources": store.snapshot_sources(site_id, kind)})

    def read_payload(self, limit=8192):
        content_length = int(self.headers.get("Content-Length", "0"))
        if not 0 < content_length <= limit:
            raise ValueError("Het verzoek is leeg of te groot.")
        data = json.loads(self.rfile.read(content_length).decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Stuur een JSON-object.")
        return data

    def do_POST(self):
        if (self.headers.get("X-HA-SEO") != "1" or self.headers.get_content_type() != "application/json"
                or self.headers.get("Sec-Fetch-Site") in {"cross-site", "same-site"}):
            self.json(HTTPStatus.FORBIDDEN, {"error": "Open HA SEO vanuit de eigen Home Assistant-omgeving."})
            return
        try:
            path = urlsplit(self.path).path
            data = self.read_payload(48 * 1024 * 1024) if path == "/api/data" else self.read_payload()
            if path == "/api/data":
                self.create_snapshot(data)
            elif path == "/api/backlinks":
                self.update_backlinks(data)
            elif path == "/api/search-console":
                self.update_search_console(data)
            elif path == "/api/sites":
                self.create_site(data)
            elif path == "/api/audits":
                self.create_audit(data)
            else:
                self.json(HTTPStatus.NOT_FOUND, {"error": "Pagina niet gevonden."})
        except (json.JSONDecodeError, UnicodeDecodeError):
            self.json(HTTPStatus.BAD_REQUEST, {"error": "Ongeldige JSON."})
        except ValueError as error:
            self.json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
        except search_console.SearchConsoleError as error:
            self.json(HTTPStatus.BAD_GATEWAY, {"error": str(error)})
        except sqlite3.IntegrityError:
            self.json(HTTPStatus.CONFLICT, {"error": "Deze URL staat al in je sites."})
        except sqlite3.OperationalError:
            self.json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "Opslag tijdelijk niet beschikbaar. Probeer opnieuw."})

    def update_backlinks(self, data):
        store = self.server.store
        action = data.get("action")
        if action in ("configure", "disconnect"):
            credentials = backlinks_provider.credentials_from(data) if action == "configure" else None
            store.set_backlink_credentials(credentials)
            self.json(HTTPStatus.OK, {"configured": credentials is not None})
            return
        if action != "sync":
            raise ValueError("Kies een geldige backlinkactie.")
        site_id, limit = data.get("site_id"), data.get("limit")
        if type(site_id) is not int or not 1 <= site_id < 2**63:
            raise ValueError("Kies een opgeslagen site.")
        if type(limit) is not int or limit not in backlinks_provider.LIMITS:
            raise ValueError("Kies een geldig maximum aantal domeinen.")
        site_url = store.audit_url(site_id)
        if not site_url:
            raise ValueError("Site niet gevonden.")
        credentials = store.backlink_credentials()
        if not credentials:
            raise ValueError("Stel CrawlGraph eerst in onder Instellingen.")
        if not BACKLINK_SLOT.acquire(blocking=False):
            self.json(HTTPStatus.CONFLICT, {"error": "Er loopt al een backlinkaanvraag."})
            return

        self.server.active_backlink_site = site_id
        self.server.backlink_errors.pop(site_id, None)
        try:
            threading.Thread(target=self.complete_backlinks, args=(credentials, site_id, site_url, limit),
                             daemon=True).start()
        except RuntimeError:
            self.server.active_backlink_site = None
            BACKLINK_SLOT.release()
            self.json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "De backlinkaanvraag kon niet worden gestart."})
            return
        self.json(HTTPStatus.ACCEPTED, {"running": True})

    def complete_backlinks(self, credentials, site_id, site_url, limit):
        server = self.server
        try:
            report = backlinks_provider.backlink_report(credentials, site_url, limit)
            server.store.save_backlink_report(site_id, report)
        except backlinks_provider.BacklinksError as error:
            server.backlink_errors[site_id] = str(error)
        except (sqlite3.Error, TypeError, AttributeError, ValueError):
            server.backlink_errors[site_id] = "Het backlinkrapport kon niet worden verwerkt."
        finally:
            server.active_backlink_site = None
            BACKLINK_SLOT.release()

    def update_search_console(self, data):
        action = data.get("action")
        if action not in ("prepare_oauth", "finish_oauth", "disconnect", "properties", "sync"):
            raise ValueError("Kies een geldige Search Console-actie.")
        if not SEARCH_CONSOLE_SLOT.acquire(blocking=False):
            self.json(HTTPStatus.CONFLICT, {"error": "Er loopt al een Search Console-aanvraag. Probeer het zo opnieuw."})
            return
        try:
            result = self.search_console_action(action, data)
        finally:
            SEARCH_CONSOLE_SLOT.release()
        self.json(HTTPStatus.OK, result)

    def search_console_action(self, action, data):
        store = self.server.store
        if action in ("prepare_oauth", "finish_oauth"):
            return self.search_console_oauth(action, data)
        if action == "disconnect":
            self.server.pending_oauth = None
            store.set_search_console_credentials(None)
            return {"connected": False}

        site_id = data.get("site_id")
        if type(site_id) is not int or not 1 <= site_id < 2**63:
            raise ValueError("Kies een opgeslagen site.")
        site_url = store.audit_url(site_id)
        if site_url is None:
            raise ValueError("Site niet gevonden.")
        credentials = store.search_console_credentials()
        if not credentials:
            raise ValueError("Koppel eerst een Google-account.")
        token = search_console.access_token(credentials)
        properties = search_console.properties(token, site_url)
        if action == "properties":
            return {"properties": properties}

        property_url, days = data.get("property"), data.get("days")
        if property_url not in properties:
            raise ValueError("Kies een toegankelijke Google-property die bij deze site past.")
        if type(days) is not int or days not in search_console.PERIODS:
            raise ValueError("Kies een periode van 7, 28 of 90 dagen.")
        report = search_console.performance(token, property_url, days)
        store.save_search_console_report(site_id, report)
        return {"report": report}

    def search_console_oauth(self, action, data):
        origin = self.headers.get("Origin", "")
        if not re.fullmatch(r"(?:https://[a-zA-Z0-9.-]+|http://(?:localhost|127\.0\.0\.1))(?::[0-9]{1,5})?", origin):
            raise ValueError("Open Home Assistant via het HTTPS-adres dat je bij Google hebt ingesteld.")
        if action == "prepare_oauth":
            client = search_console.oauth_client(data)
            nonce = secrets.token_urlsafe(32)
            self.server.pending_oauth = (origin, nonce, time.monotonic() + 600, client)
            return {"nonce": nonce, "scope": search_console.SCOPE}

        pending = getattr(self.server, "pending_oauth", None)
        if pending is not None and time.monotonic() > pending[2]:
            self.server.pending_oauth = pending = None
        nonce, code = data.get("nonce"), data.get("code")
        if (pending is None or origin != pending[0]
                or not isinstance(nonce, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", nonce)
                or not secrets.compare_digest(nonce, pending[1])):
            raise ValueError("De Google-aanmelding is verlopen. Start de koppeling opnieuw.")
        if not isinstance(code, str) or not 1 <= len(code) <= 4096:
            raise ValueError("Google heeft geen geldige aanmeldcode teruggegeven.")
        self.server.pending_oauth = None
        credentials = search_console.exchange_code(pending[3], code, origin)
        self.server.store.set_search_console_credentials(credentials)
        return {"connected": True}

    def create_snapshot(self, data):
        site_id, kind, source, day = (data.get(key) for key in ("site_id", "kind", "source", "date"))
        if type(site_id) is not int or not 1 <= site_id < 2**63 or kind not in ("keywords", "backlinks"):
            raise ValueError("Selecteer een site en een rapport.")
        csv_format = data.get("format", "generic")
        if csv_format != "generic":
            if kind != "backlinks" or not isinstance(csv_format, str) or csv_format not in GOOGLE_LINK_EXPORTS:
                raise ValueError("Kies een geldig CSV-formaat.")
            source = GOOGLE_LINK_EXPORTS[csv_format]
        if not isinstance(source, str) or not 1 <= len(source.strip()) <= 80:
            raise ValueError("Geef de bron van de export op.")
        if not isinstance(day, str) or len(day) != 10 or date.fromisoformat(day).isoformat() != day:
            raise ValueError("Vul een geldige einddatum van de export in.")
        content = data.get("csv")
        size = 512 * 1024 if csv_format == "generic" else 24 * 1024 * 1024
        if not isinstance(content, str) or len(content.encode("utf-8")) > size:
            raise ValueError("Kies een CSV-bestand van maximaal " + ("512 KiB." if csv_format == "generic" else "24 MiB."))
        store = self.server.store
        url = store.audit_url(site_id)
        if url is None:
            self.json(HTTPStatus.NOT_FOUND, {"error": "Site niet gevonden."})
            return
        rows = import_rows(kind, content, url, csv_format)
        store.save_snapshot(site_id, kind, source.strip(), day, rows)
        self.json(HTTPStatus.CREATED, {"rows": len(rows), "source": source.strip()})

    def create_site(self, data):
        name = data.get("name")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 100:
            raise ValueError("Vul een sitenaam van 1 tot 100 tekens in.")
        url = normalize_url(data.get("url"))
        site_id = self.server.store.add(name.strip(), url)
        self.json(HTTPStatus.CREATED, {"id": site_id})

    def create_audit(self, data):
        kind = data.get("kind", "page")
        if kind not in ("page", "site"):
            raise ValueError("Kies een geldige audit.")
        page_limit = data.get("page_limit", DEFAULT_PAGE_LIMIT)
        if kind == "site" and (type(page_limit) is not int or page_limit not in PAGE_LIMITS):
            raise ValueError("Kies 12, 25 of 50 URL’s.")
        site_id = data.get("site_id")
        if type(site_id) is not int or not 1 <= site_id < 2**63:
            raise ValueError("Kies een opgeslagen site.")
        store = self.server.store
        url = store.audit_url(site_id)
        if url is None:
            self.json(HTTPStatus.NOT_FOUND, {"error": "Site niet gevonden."})
            return
        if not AUDIT_SLOT.acquire(blocking=False):
            self.json(HTTPStatus.CONFLICT, {"error": "Er loopt al een audit. Probeer het zo opnieuw."})
            return
        if kind == "site":
            self.server.failed_site = None
            self.server.active_site = site_id
            try:
                threading.Thread(target=self.complete_technical_audit, args=(site_id, url, page_limit), daemon=True).start()
            except RuntimeError:
                self.server.active_site = None
                AUDIT_SLOT.release()
                self.json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "De audit kon niet worden gestart."})
                return
            self.json(HTTPStatus.ACCEPTED, {"running": True})
            return
        try:
            report = run_audit(url)
            store.save_report(site_id, report)
        finally:
            AUDIT_SLOT.release()
        self.json(HTTPStatus.OK, report)


    def complete_technical_audit(self, site_id, url, page_limit):
        server = self.server
        try:
            server.store.save_report(site_id, run_audit(url, "site", page_limit), "site")
        except (OSError, sqlite3.Error):
            server.failed_site = site_id
        finally:
            server.active_site = None
            AUDIT_SLOT.release()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dev", action="store_true", help="Sta uitsluitend lokale browserverzoeken toe")
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument("--data", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    data = args.data or (Path(".dev-data") if args.dev else Path("/data"))
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    store = Store(data / "ha-seo.sqlite3")
    bind = "127.0.0.1" if args.dev else "0.0.0.0"
    peer = bind if args.dev else SUPERVISOR_IP
    with Server((bind, args.port), store, peer, args.dev) as server:
        print(f"HA SEO luistert op {bind}:{server.server_port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
