import json
import sqlite3
import sys
import tempfile
import unittest
from io import BytesIO
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ha_seo"))

from audit import audit
from fetcher import FetchError, Response, connect_request, normalize_url, public_address
from search_console import SearchConsoleError
from server import Handler, Store
from site_audit import rule_matches, sitemap_entries, technical_audit

URL = "https://example.com/"
HTML = b"""<!doctype html><html lang="nl"><head><title>Voorbeeld</title>
<meta name="description" content="Beschrijving"><meta name="viewport" content="width=device-width">
<link rel="canonical" href="/">
</head><body><h1>Voorbeeldsite</h1><a href="/blog">Blog</a>
<a href="https://example.org/">Extern</a><img src="logo.png" alt=""></body></html>"""


def response(content=HTML, status=200, url=URL, mime="text/html", robots_tag=""):
    return Response(url, status, {"Content-Type": mime, "X-Robots-Tag": robots_tag}, content, 0)


class AuditTest(unittest.TestCase):
    def test_scored_page_and_robots(self):
        def request(url, *_args):
            if url == URL:
                return response()
            self.assertEqual(url, URL + "robots.txt")
            return response(b"User-agent: *\nSitemap: https://example.com/sitemap.xml\n",
                            url=url, mime="text/plain")

        result = audit(URL, request)
        details = {check["key"]: check["detail"] for check in result["checks"]}
        self.assertEqual(result["score"], 100)
        self.assertIn("1 uniek intern en 1 uniek uitgaand", details["links"])
        self.assertIn("1 unieke verwijzingen", details["sitemap"])

    def test_missing_fields_and_noindex(self):
        result = audit(URL, lambda *_: response(b"<body><img src=logo.png></body>", robots_tag="noindex"))
        states = {check["key"]: check["status"] for check in result["checks"]}
        self.assertEqual(states["title"], "error")
        self.assertEqual(states["index"], "warning")
        self.assertEqual(states["alt"], "warning")

    def test_unavailable_page_has_no_score(self):
        result = audit(URL, lambda *_: response(status=403))
        self.assertIsNone(result["score"])
        self.assertEqual(result["status"], "incomplete")

    def test_normalization_and_public_address_checks(self):
        self.assertEqual(normalize_url("Example.COM#fragment"), URL)
        for url in ("http://127.0.0.1", "http://host.local", "http://example.com:8080", "https://u@example.com"):
            with self.subTest(url=url), self.assertRaises(FetchError):
                normalize_url(url)
        for address in ("127.0.0.1", "100.64.0.1", "172.30.32.2", "::1", "64:ff9b::a00:1", "224.1.2.3"):
            with self.subTest(address=address):
                self.assertFalse(public_address(address))

    def test_private_dns_result_is_rejected_even_when_public_dns_also_exists(self):
        addresses = [(2, 1, 6, "", ("1.1.1.1", 443)), (2, 1, 6, "", ("192.168.1.1", 443))]
        with patch("fetcher.socket.getaddrinfo", return_value=addresses), self.assertRaises(FetchError):
            connect_request(URL)


class AppTest(unittest.TestCase):
    def test_site_audit_reload_and_security_export(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "sites.db"
            server = SimpleNamespace(store=Store(database), dev=True, active_backlink_site=None, backlink_errors={})
            self.exercise_app(server, database)

    def exercise_app(self, server, database):
        def request(path, body=None, headers=None):
            data = b"" if body is None else json.dumps(body).encode()
            method = "GET" if body is None else "POST"
            lines = [f"{method} {path} HTTP/1.1", f"Content-Length: {len(data)}"]
            lines.extend(f"{key}: {value}" for key, value in (headers or {}).items())
            raw = "\r\n".join(lines + ["", ""]).encode() + data
            output = BytesIO()
            handler = Handler.__new__(Handler)
            handler.rfile = BytesIO(raw)
            handler.wfile = output
            handler.server = server
            handler.client_address = ("127.0.0.1", 0)
            handler.handle_one_request()
            head, content = output.getvalue().split(b"\r\n\r\n", 1)
            status = int(head.split(b" ", 2)[1])
            return status, json.loads(content) if b"application/json" in head else content

        headers = {"Content-Type": "application/json", "X-HA-SEO": "1"}
        self.assertIn(b"SEO-overzicht", request("/")[1])
        self.assertIn(b"Versie 0.5.1", request("/")[1])
        site = {"name": "Voorbeeld", "url": URL}
        self.assertEqual(request("/api/sites", site)[0], 403)
        self.assertEqual(request("/api/sites", site, {**headers, "Sec-Fetch-Site": "cross-site"})[0], 403)
        status, created = request("/api/sites", site, headers)
        self.assertEqual(status, 201)
        self.assertEqual(request("/api/sites", site, headers)[0], 409)
        site_id = created["id"]
        backlinks_path = "/api/backlinks"
        backlinks_query = f"{backlinks_path}?site_id={site_id}"
        self.assertEqual(request(backlinks_query), (200, {"configured": False, "running": False,
                                                         "last_error": None, "report": None}))
        backlink_account = {"action": "configure", "key": "cg_live_fixture_test_key"}
        self.assertEqual(request(backlinks_path, backlink_account, headers), (200, {"configured": True}))
        self.assertNotIn("cg_live_fixture_test_key", json.dumps(request(backlinks_query)))
        sync_backlinks = {"action": "sync", "site_id": site_id, "limit": 1000}
        with patch("server.threading.Thread") as thread, patch("backlinks_provider.backlink_report",
                                                               return_value={"rows": []}):
            def start_backlinks():
                task = thread.call_args.kwargs
                task["target"](*task["args"])
            thread.return_value.start.side_effect = start_backlinks
            self.assertEqual(request(backlinks_path, sync_backlinks, headers)[0], 202)
        self.assertEqual(request(backlinks_query)[1]["report"], {"rows": []})
        self.assertIsNone(request(backlinks_query + "&status_only=1")[1]["report"])
        gsc_path = "/api/search-console"
        gsc_query = f"{gsc_path}?site_id={site_id}"
        origin = "https://ha.example.com"
        oauth_headers = {**headers, "Origin": origin}
        account = {"action": "prepare_oauth", "client_id": "test.apps.googleusercontent.com",
                   "client_secret": "fixture-secret"}
        self.assertEqual(request(gsc_path, account)[0], 403)
        self.assertEqual(request(gsc_path, account, headers)[0], 400)
        status, pending = request(gsc_path, account, oauth_headers)
        self.assertEqual(status, 200)
        self.assertNotIn("fixture-secret", json.dumps(pending))
        finish = {"action": "finish_oauth", "nonce": pending["nonce"], "code": "fixture-code"}
        self.assertEqual(request(gsc_path, finish, {**headers, "Origin": "https://other.example.com"})[0], 400)

        def google_fixture(host, path, *, token=None, data=None, json_body=None):
            if host == "oauth2.googleapis.com":
                if data["grant_type"] == "authorization_code":
                    self.assertEqual(data["redirect_uri"], origin)
                    self.assertEqual(data["code"], "fixture-code")
                    return {"scope": pending["scope"], "refresh_token": "fixture-refresh"}
                self.assertEqual(data["scope"], "https://www.googleapis.com/auth/webmasters.readonly")
                self.assertEqual(data["refresh_token"], "fixture-refresh")
                return {"access_token": "fixture-access"}
            self.assertEqual(token, "fixture-access")
            if path == "/webmasters/v3/sites":
                return {"siteEntry": [
                    {"siteUrl": "sc-domain:example.com", "permissionLevel": "siteFullUser"},
                    {"siteUrl": URL, "permissionLevel": "siteRestrictedUser"},
                    {"siteUrl": "sc-domain:ample.com", "permissionLevel": "siteOwner"},
                    {"siteUrl": URL + "blog/", "permissionLevel": "siteOwner"},
                ]}
            self.assertEqual(path, "/webmasters/v3/sites/sc-domain%3Aexample.com/searchAnalytics/query")
            dimension = json_body["dimensions"]
            self.assertEqual(json_body["dataState"], "final")
            row = {"clicks": 10, "impressions": 100, "ctr": 0.1, "position": 3.5}
            if dimension:
                row["clicks"] = 4
                row["keys"] = [{"query": "wc papier", "page": URL, "date": json_body["startDate"]}[dimension[0]]]
            return {"rows": [row]}

        with patch("search_console.request_google", google_fixture):
            self.assertEqual(request(gsc_path, finish, oauth_headers), (200, {"connected": True}))
            self.assertEqual(request(gsc_path, finish, oauth_headers)[0], 400)
            self.assertEqual(request(gsc_query)[1], {"connected": True, "report": None})
            status, received = request(gsc_path, {"action": "properties", "site_id": site_id}, headers)
            self.assertEqual((status, received), (200, {"properties": [URL, "sc-domain:example.com"]}))
            sync = {"action": "sync", "site_id": site_id, "property": "sc-domain:example.com", "days": 28}
            self.assertEqual(request(gsc_path, {**sync, "property": "sc-domain:ample.com"}, headers)[0], 400)
            status, result = request(gsc_path, sync, headers)
            self.assertEqual(status, 200)
        saved = result["report"]
        self.assertEqual(saved["totals"]["clicks"], 10)
        self.assertEqual(saved["queries"][0]["clicks"], 4)
        self.assertEqual(saved["pages"][0]["label"], URL)
        self.assertEqual(saved["daily"][0]["label"], saved["start"])
        with patch("search_console.request_google", side_effect=SearchConsoleError("Tijdelijke fout")):
            self.assertEqual(request(gsc_path, sync, headers)[0], 502)
        self.assertEqual(request(gsc_query)[1], {"connected": True, "report": saved})
        self.assertEqual(Store(database).get_search_console_report(site_id), saved)
        self.assertEqual(request(gsc_path, {"action": "disconnect"}, headers)[0], 200)
        self.assertEqual(request(gsc_query)[1], {"connected": False, "report": None})

        report = {"score": 100}
        with patch("server.run_audit", return_value=report):
            status, received = request("/api/audits", {"site_id": created["id"]}, headers)
        self.assertEqual((status, received), (200, report))
        self.assertEqual(Store(database).sites()[0]["report"], report)
        _, history = request(f'/api/history?site_id={created["id"]}')
        entry = history["history"][0]
        self.assertEqual(entry["kind"], "page")
        self.assertEqual(request(f'/api/history?site_id={created["id"]}&audit_id={entry["id"]}')[1]["score"], 100)
        with patch("server.threading.Thread") as thread, patch("server.run_audit", return_value={"rows": []}):
            def start_inline():
                task = thread.call_args.kwargs
                task["target"](*task["args"])
            thread.return_value.start.side_effect = start_inline
            self.assertEqual(request("/api/audits", {"site_id": created["id"], "kind": "site"}, headers)[0], 202)
        _, history = request(f'/api/history?site_id={created["id"]}')
        self.assertEqual([item["kind"] for item in history["history"]], ["site", "page"])
        self.assertEqual(Store(database).sites()[0]["report"], report)
        data = {"site_id": created["id"], "kind": "keywords", "source": "Search Console", "date": "2026-12-12",
                "csv": "Top queries,Clicks,Impressions,Position\nwc papier,10,200,7.2\n"}
        self.assertEqual(request("/api/data", data)[0], 403)
        self.assertEqual(request("/api/data", {**data, "date": "2026-02-31"}, headers)[0], 400)
        self.assertEqual(request("/api/data", data, headers)[0], 201)
        links = {"site_id": site_id, "kind": "backlinks", "format": "google_latest", "date": "2026-12-12",
                 "csv": "Links,Last crawled\nhttps://news.example.org/vermelding,2026-12-11\n"}
        self.assertEqual(request("/api/data", links, headers)[0], 201)
        links["format"] = "google_sample"
        links["csv"] = "Links\nhttps://reviews.example.org/review\n"
        self.assertEqual(request("/api/data", links, headers)[0], 201)
        _, imported_links = request(f"/api/data?site_id={site_id}&kind=backlinks")
        self.assertEqual(len(imported_links["sources"]), 2)
        self.assertEqual(imported_links["snapshot"]["rows"][0]["target"], "")
        self.assertEqual(imported_links["snapshot"]["rows"][0]["host"], "reviews.example.org")
        _, imported = request('/api/data?site_id=1&kind=keywords')
        self.assertEqual(imported["snapshot"]["rows"][0]["position"], 7.2)
        _, security = request("/api/security")
        self.assertEqual(security["app"], "HA SEO")
        self.assertIsNone(security["cves"])
        self.assertNotIn(URL, json.dumps(security))


class TechnicalAuditTest(unittest.TestCase):
    def test_sitemap_fallback_robots_broken_links_and_duplicates(self):
        requests = []
        sitemap = b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://example.com/duplicate</loc></url></urlset>'
        links = b'<a href="/gone">Kapotte link</a><a href="/private/data">Privaat</a>'
        root_html = HTML.replace(b'<img src="logo.png" alt="">', links)
        resources = {
            URL: response(root_html),
            URL + "robots.txt": response(b"User-agent: *\nDisallow: /private/*\n", url=URL + "robots.txt", mime="text/plain"),
            URL + "sitemap.xml": response(sitemap, url=URL + "sitemap.xml", mime="text/xml"),
            URL + "gone": response(b"", status=410, url=URL + "gone"),
            URL + "blog": response(b"", status=200, url=URL + "blog", mime="application/pdf"),
            URL + "duplicate": response(HTML, url=URL + "duplicate"),
        }

        def request(url, *_args, guard):
            guard(url)
            requests.append(url)
            return resources[url]

        report = technical_audit(URL, request)
        rows = {row["url"]: row for row in report["rows"]}
        self.assertEqual(report["sitemap_sample"], 1)
        self.assertIn(URL + "sitemap.xml", requests)
        self.assertNotIn(URL + "private/data", requests)
        self.assertNotIn("https://example.org/", requests)
        self.assertEqual(rows[URL + "private/data"]["status"], "blocked")
        self.assertEqual(rows[URL + "gone"]["status"], "missing")
        self.assertEqual(rows[URL + "gone"]["source"], URL)
        self.assertEqual(len(report["duplicates"]), 2)

    def test_robot_matching_and_xml_limits(self):
        self.assertTrue(rule_matches("/private/foo?x=1", "/private/*?x=1$"))
        self.assertFalse(rule_matches("/private/foo?x=10", "/private/*?x=1$"))
        self.assertTrue(rule_matches("/tmp/archive", "/%74mp/"))
        with self.assertRaises(FetchError):
            sitemap_entries(b'<!DOCTYPE urlset [<!ENTITY x "test">]><urlset/>')

    def test_legacy_audit_migrates_once(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "sites.db"
            with sqlite3.connect(database) as db:
                db.execute("CREATE TABLE sites (id INTEGER PRIMARY KEY, name TEXT, url TEXT, report TEXT)")
                db.execute("INSERT INTO sites VALUES (1, ?, ?, ?)", ("Voorbeeld", URL, '{"score": 96}'))
            db.close()
            store = Store(database)
            self.assertEqual(store.history(1)[0]["score"], 96)
            self.assertEqual(len(Store(database).history(1)), 1)
