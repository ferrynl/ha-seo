"""Home Assistant Ingress server and local site storage."""
import argparse
import json
import mimetypes
import os
import sqlite3
import stat
import subprocess
import sys
import threading
from contextlib import closing
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from fetcher import normalize_url
from security_center import export_report

ROOT = Path(__file__).resolve().parent
VERSION = "0.2.0"
STATIC = {"/": "index.html", "/app.js": "app.js", "/style.css": "style.css"}
AUDIT_SLOT = threading.Lock()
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
            return {**json.loads(row["report"]), "kind": row["kind"]} if row else None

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


def run_audit(url, kind="page"):
    technical = kind == "site"
    timeout = 45 if technical else 24
    script = "site_audit.py" if technical else "audit.py"
    try:
        # A separate worker enforces a total deadline even when DNS or the peer stalls.
        result = subprocess.run(
            [sys.executable, str(ROOT / script), url],
            capture_output=True, encoding="utf-8", timeout=timeout,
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

    def send_body(self, status, content, mime):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; base-uri 'none'; form-action 'none'; "
                         "object-src 'none'; frame-ancestors 'self'")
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
            self.send_body(HTTPStatus.OK, file.read_bytes(), mime + "; charset=utf-8")
        elif path == "/api/sites":
            self.json(HTTPStatus.OK, {"sites": self.server.store.sites()})
        elif path == "/api/history":
            self.get_history(parse_qs(location.query))
        elif path == "/api/security":
            self.json(HTTPStatus.OK, self.security_report())
        else:
            self.json(HTTPStatus.NOT_FOUND, {"error": "Pagina niet gevonden."})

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

    def read_payload(self):
        content_length = int(self.headers.get("Content-Length", "0"))
        if not 0 < content_length <= 8192:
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
            data = self.read_payload()
            if path == "/api/sites":
                self.create_site(data)
            elif path == "/api/audits":
                self.create_audit(data)
            else:
                self.json(HTTPStatus.NOT_FOUND, {"error": "Pagina niet gevonden."})
        except (json.JSONDecodeError, UnicodeDecodeError):
            self.json(HTTPStatus.BAD_REQUEST, {"error": "Ongeldige JSON."})
        except ValueError as error:
            self.json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
        except sqlite3.IntegrityError:
            self.json(HTTPStatus.CONFLICT, {"error": "Deze URL staat al in je sites."})
        except sqlite3.OperationalError:
            self.json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "Opslag tijdelijk niet beschikbaar. Probeer opnieuw."})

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
                threading.Thread(target=self.complete_technical_audit, args=(site_id, url), daemon=True).start()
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


    def complete_technical_audit(self, site_id, url):
        server = self.server
        try:
            server.store.save_report(site_id, run_audit(url, "site"), "site")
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
