import gzip
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from http.client import HTTPConnection

from test_app import HTML, URL, response
from audit import audit
from audit_report import compare_findings, graph_metrics
from fetcher import FetchError
from search_data import import_rows, present_snapshot
from server import Server, Store
from site_audit import robots_rules, rule_matches, sitemap_entries, technical_audit


class SiteReportTests(unittest.TestCase):
    def crawl(self, pages, robots=b"User-agent: *\n", sitemap=b"", limit=12):
        def request(url, *_args, guard):
            guard(url)
            if url == URL + "robots.txt":
                return response(robots, url=url, mime="text/plain")
            if url == URL + "sitemap.xml":
                return response(sitemap, url=url, mime="application/xml", status=200 if sitemap else 404)
            return pages[url]
        return technical_audit(URL, request, page_limit=limit)

    def test_grouped_server_and_link_errors_have_affected_urls(self):
        html = HTML + b'<a href="/gone">Gone</a><a href="/problem">Problem</a>'
        report = self.crawl({URL: response(html), URL + "blog": response(status=403, url=URL + "blog"),
                             URL + "gone": response(status=404, url=URL + "gone"),
                             URL + "problem": response(status=503, url=URL + "problem")})
        groups = {item["key"]: item for item in report["issue_groups"]}
        self.assertEqual(groups["missing"]["urls"], [URL + "gone"])
        self.assertEqual(groups["server_error"]["status"], "error")
        self.assertEqual(report["issue_summary"]["error"], 2)

    def test_robots_precedence_and_query_boundaries(self):
        rules, _ = robots_rules("User-agent: *\nDisallow: /\n"
                               "User-agent: HA-SEO\nDisallow: /catalog/*\nAllow: /catalog/public$\n")
        self.assertEqual(rules, [("disallow", "/catalog/*"), ("allow", "/catalog/public$")])
        self.assertTrue(rule_matches("/catalog/public", rules[1][1]))
        self.assertFalse(rule_matches("/catalog/public?tag=x", rules[1][1]))

    def test_graph_uses_shortest_observed_route_and_deduplicates_redirects(self):
        rows = [{"url": URL + "alias", "final_url": URL + "page"}]
        edges = {URL: {URL + "alias", URL + "section"}, URL + "section": {URL + "page"}, URL + "page": {URL}}
        links, incoming, depth = graph_metrics(rows, edges, URL)
        self.assertEqual(links[URL], {URL + "page", URL + "section"})
        self.assertEqual(incoming[URL + "page"], {URL, URL + "section"})
        self.assertEqual(depth[URL + "page"], 1)

    def test_page_caps_and_duplicate_fragment_discovery(self):
        links = b"".join(f'<a href="/p{i}#one">link</a><a href="/p{i}#two">same</a>'.encode() for i in range(60))
        pages = {URL: response(links), **{URL + f"p{i}": response(status=404, url=URL + f"p{i}") for i in range(60)}}
        for limit in (12, 25, 50):
            with self.subTest(limit=limit):
                result = self.crawl(pages, limit=limit)
                self.assertEqual(len(result["rows"]), limit)
                self.assertEqual(len({row["url"] for row in result["rows"]}), limit)
                self.assertTrue(result["limited"])
        with self.assertRaises(ValueError):
            self.crawl(pages, limit=10000)

    def test_html_checks_report_observed_markup_problems(self):
        html = b"""<html><head><title>Test</title><link rel="alternate" hreflang="broken" href="/">
        <script type="application/ld+json">{"@type": "Product"}</script>
        <script type="application/ld+json">{bad}</script></head>
        <body><h1>Test</h1><img src="http://example.com/image.jpg" alt="Test"></body></html>"""
        result = audit(URL, lambda *_: response(html))
        issues = {item["key"]: item["status"] for item in result["checks"]}
        self.assertEqual({key: issues[key] for key in ("jsonld", "hreflang", "mixed", "viewport")},
                         dict.fromkeys(("jsonld", "hreflang", "mixed", "viewport"), "warning"))

    def test_sitemap_index_from_gzip_and_invalid_format(self):
        body = b'<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><sitemap><loc>https://example.com/x.xml</loc></sitemap></sitemapindex>'
        self.assertEqual(sitemap_entries(gzip.compress(body)), ("sitemapindex", [URL + "x.xml"]))
        with self.assertRaises(FetchError):
            sitemap_entries(b"<html/>")

    def test_sitemap_noindex_finding(self):
        sitemap = b"<urlset><url><loc>https://example.com/hidden</loc></url></urlset>"
        pages = {URL: response(b"<html/>"), URL + "hidden": response(b"<html/>", url=URL + "hidden", robots_tag="noindex")}
        result = self.crawl(pages, sitemap=sitemap)
        groups = {row["key"]: row["urls"] for row in result["issue_groups"]}
        self.assertEqual(groups["sitemap_index"], [URL + "hidden"])
        self.assertEqual(groups["sitemap_only"], [URL + "hidden"])

    def test_comparison_excludes_unobserved_urls(self):
        old = {"rows": [{"url": URL, "status": "html"}, {"url": URL + "absent", "status": "html"}],
               "issue_groups": [{"key": "alt", "urls": [URL, URL + "absent"]}]}
        new = {"rows": [{"url": URL, "status": "html"}], "issue_groups": []}
        self.assertEqual(compare_findings(new, old), {"shared": 1, "added": 0, "removed": 1, "previous_date": None})

    def test_unreachable_robots_stops_page_crawl(self):
        report = technical_audit(URL, lambda url, *_args, **_kwargs: response(status=503, url=url))
        self.assertEqual(report["rows"][0]["status"], "blocked")
        self.assertEqual(report["status"], "incomplete")


class SearchDataTests(unittest.TestCase):
    def test_search_console_dutch_and_english(self):
        dutch = "\ufeffMeest voorkomende zoekopdrachten;Klikken;Vertoningen;CTR;Positie\npapier;11;150;7,33%;5,25\n"
        english = "Top queries,Clicks,Impressions,CTR,Position\npapier,11,150,7.33%,5.25\n"
        self.assertEqual(import_rows("keywords", dutch, URL), import_rows("keywords", english, URL))
        self.assertEqual(import_rows("keywords", dutch, URL)[0]["position"], 5.25)

    def test_invalid_keyword_rows_are_rejected(self):
        for row in ("papier,-1,50,5", "papier,20,10,5", "papier,0,50,NaN", "papier,10,20"):
            with self.subTest(row=row), self.assertRaisesRegex(ValueError, "CSV-regel 2"):
                import_rows("keywords", "Query,Clicks,Impressions,Position\n" + row, URL)

    def test_backlinks_scope_and_deduplication(self):
        lines = "Source URL,Target URL,Anchor Text\nhttps://news.example.org/article,https://example.com/item,Example\n"
        self.assertEqual(len(import_rows("backlinks", lines + lines.splitlines()[1], URL)), 1)
        for link in ("https://example.com/local,https://example.com/item", "https://example.org/a,https://other.example.net/"):
            with self.subTest(link=link), self.assertRaises(ValueError):
                import_rows("backlinks", "Source URL,Target URL\n" + link, URL)

    def test_new_and_missing_links_are_snapshot_differences(self):
        def snapshot(date, path):
            rows = import_rows("backlinks", f"Source URL,Target URL\nhttps://example.org/{path},{URL}\n", URL)
            return {"rows": rows, "date": date}
        current = snapshot("2026-12-12", "new")
        previous = snapshot("2026-12-11", "old")
        data = present_snapshot("backlinks", current, previous)
        self.assertEqual((data["metrics"]["new"], data["metrics"]["absent"]), (1, 1))
        self.assertIsNone(present_snapshot("backlinks", current, None)["metrics"]["new"])

    def test_snapshot_replacement_and_comparison_stay_within_source(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory) / "sites.db")
            site = store.add("Test", URL)
            row = {"query": "q", "clicks": 2, "impressions": 10, "position": 9}
            store.save_snapshot(site, "keywords", "Provider A", "2026-12-09", [row])
            store.save_snapshot(site, "keywords", "Provider B", "2026-12-10", [row])
            store.save_snapshot(site, "keywords", "Provider A", "2026-12-11", [{**row, "position": 8}])
            store.save_snapshot(site, "keywords", "Provider A", "2026-12-11", [{**row, "position": 7}])
            data = Store(store.path).snapshots(site, "keywords")
            self.assertEqual(data["previous_date"], "2026-12-09")
            self.assertEqual((data["rows"][0]["position"], data["rows"][0]["previous_position"]), (7, 9))


@unittest.skipUnless(os.environ.get("HA_SEO_HTTP_TEST") == "1", "Requires loopback access; enabled in CI")
class TestRealHTTP(unittest.TestCase):
    def test_background_audit_and_static_assets_over_http(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory) / "sites.db")
            with Server(("127.0.0.1", 0), store, "127.0.0.1", True) as server:
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                def request(method, path, body=None, headers=None):
                    connection = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                    try:
                        connection.request(method, path, body, headers or {})
                        result = connection.getresponse()
                        return result.status, result.read()
                    finally:
                        connection.close()

                def get(path):
                    return request("GET", path)[1]

                def post(path, values):
                    status, body = request("POST", path, json.dumps(values).encode(),
                                           {"Content-Type": "application/json", "X-HA-SEO": "1"})
                    return status, json.loads(body)

                try:
                    self.assertIn(b"search-data.js", get("/"))
                    self.assertIn(b"function refreshData", get("/search-data.js"))
                    _, created = post("/api/sites", {"name": "Test", "url": URL})
                    site = created["id"]
                    history = f"/api/history?site_id={site}"
                    report = {"kind": "site", "rows": [], "status": "complete"}
                    with patch("server.run_audit", return_value=report) as worker:
                        status, _ = post("/api/audits", {"kind": "site", "site_id": site, "page_limit": 50})
                        self.assertEqual(status, 202)
                        deadline = time.monotonic() + 3
                        entries = []
                        while time.monotonic() < deadline and not entries:
                            entries = json.loads(get(history))["history"]
                            if not entries:
                                time.sleep(0.02)
                        self.assertTrue(entries)
                        self.assertEqual(json.loads(get(history + f"&audit_id={entries[0]['id']}")), report)
                        worker.assert_called_once_with(URL, "site", 50)
                finally:
                    server.shutdown()
                    thread.join()
