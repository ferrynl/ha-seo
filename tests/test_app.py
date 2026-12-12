import json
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
from server import Handler, Store

URL = "https://example.com/"
HTML = b"""<!doctype html><html lang="nl"><head><title>Voorbeeld</title>
<meta name="description" content="Beschrijving"><link rel="canonical" href="/">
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
            server = SimpleNamespace(store=Store(database), dev=True)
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
        site = {"name": "Voorbeeld", "url": URL}
        self.assertEqual(request("/api/sites", site)[0], 403)
        self.assertEqual(request("/api/sites", site, {**headers, "Sec-Fetch-Site": "cross-site"})[0], 403)
        status, created = request("/api/sites", site, headers)
        self.assertEqual(status, 201)
        self.assertEqual(request("/api/sites", site, headers)[0], 409)
        report = {"score": 100}
        with patch("server.run_audit", return_value=report):
            status, received = request("/api/audits", {"site_id": created["id"]}, headers)
        self.assertEqual((status, received), (200, report))
        self.assertEqual(Store(database).sites()[0]["report"], report)
        _, security = request("/api/security")
        self.assertEqual(security["app"], "HA SEO")
        self.assertIsNone(security["cves"])
        self.assertNotIn(URL, json.dumps(security))
