"""Regression coverage for retained data, audit failure and report isolation."""
import gzip
import subprocess
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from test_app import URL
from fetcher import FetchError
from search_data import import_rows
from server import Store, run_audit
from site_audit import XML_LIMIT, sitemap_entries


class AuditExecutionTests(unittest.TestCase):
    def test_worker_deadline_returns_an_incomplete_report(self):
        for kind, limit, timeout in (("page", 25, 24), ("site", 12, 40), ("site", 25, 60), ("site", 50, 85)):
            with self.subTest(kind=kind, limit=limit):
                error = subprocess.TimeoutExpired(cmd=["python"], timeout=timeout)
                with patch("server.subprocess.run", side_effect=error) as worker:
                    result = run_audit(URL, kind, limit)
                self.assertEqual(worker.call_args.kwargs["timeout"], timeout)
                self.assertEqual(result["status"], "incomplete")
                self.assertIsNone(result["score"])
                self.assertEqual(result["kind"], kind)
                self.assertIn(str(timeout), result["checks"][0]["detail"])

    def test_malformed_worker_result_is_handled(self):
        child = subprocess.CompletedProcess(args=["python"], returncode=0, stdout="geen JSON")
        with patch("server.subprocess.run", return_value=child):
            result = run_audit(URL)
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["checks"][0]["status"], "error")

    def test_audit_worker_receives_selected_limit(self):
        child = subprocess.CompletedProcess(args=["python"], returncode=0, stdout='{"kind":"site"}')
        with patch("server.subprocess.run", return_value=child) as worker:
            self.assertEqual(run_audit(URL, "site", 50), {"kind": "site"})
        command = worker.call_args.args[0]
        self.assertTrue(command[1].endswith("site_audit.py"))
        self.assertEqual(command[2:], [URL, "50"])


class StorageRegressionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "sites.db"
        self.store = Store(self.path)
        self.site = self.store.add("Voorbeeld", URL)
        self.other = self.store.add("Een tweede site", "https://other.example.com/")

    def test_audit_id_from_other_site_returns_no_report(self):
        self.store.save_report(self.other, {"status": "complete", "score": 92})
        audit_id = self.store.history(self.other)[0]["id"]
        self.assertIsNone(self.store.history_report(self.site, audit_id))
        self.assertEqual(self.store.history_report(self.other, audit_id)["score"], 92)

    def test_retention_is_per_site_and_per_audit_type(self):
        for index in range(25):
            for kind in ("site", "page"):
                self.store.save_report(self.site, {"sequence": index, "status": "complete"}, kind)
        self.store.save_report(self.other, {"sequence": 100, "status": "complete"}, "page")
        reopened = Store(self.path)
        history = reopened.history(self.site)
        self.assertEqual(len(history), 40)
        for kind in ("page", "site"):
            rows = [item for item in history if item["kind"] == kind]
            self.assertEqual(len(rows), 20)
            self.assertEqual(reopened.history_report(self.site, rows[-1]["id"])["sequence"], 5)
        self.assertEqual(reopened.sites()[0]["report"]["sequence"], 24)
        self.assertEqual(len(reopened.history(self.other)), 1)

    def test_failed_write_does_not_replace_a_report(self):
        self.store.save_report(self.site, {"score": 86})
        with self.assertRaises(TypeError):
            self.store.save_report(self.site, {"score": 14, "unserializable": object()})
        self.assertEqual(Store(self.path).sites()[0]["report"], {"score": 86})
        self.assertEqual(len(self.store.history(self.site)), 1)

    def test_reopening_existing_database_preserves_site_audits_and_backlinks(self):
        self.store.save_report(self.site, {"kind": "site", "rows": []}, "site")
        rows = import_rows("backlinks", "Source URL,Target URL\nhttps://news.example.org/post,https://example.com/\n", URL)
        self.store.save_snapshot(self.site, "backlinks", "Voorbeeldbron", "2026-12-12", rows)
        reopened = Store(self.path)
        self.assertEqual(reopened.history(self.site)[0]["kind"], "site")
        self.assertEqual(reopened.snapshots(self.site, "backlinks")["metrics"]["backlinks"], 1)
        self.assertIsNone(reopened.snapshots(self.other, "backlinks"))

    def test_import_retention_keeps_the_ten_newest_dates(self):
        rows = [{"query": "papier", "clicks": 2, "impressions": 10, "position": 5}]
        for day in range(1, 13):
            self.store.save_snapshot(self.site, "keywords", "Search Console", f"2026-12-{day:02d}", rows)
        self.store.save_snapshot(self.site, "keywords", "Search Console", "2026-11-30", rows)
        with closing(self.store.connect()) as db:
            days = [row[0] for row in db.execute("SELECT date FROM seo_snapshots ORDER BY date")]
        self.assertEqual(days, [f"2026-12-{day:02d}" for day in range(3, 13)])


class ImportAndSitemapLimitsTests(unittest.TestCase):
    def test_duplicate_keyword_is_rejected_with_line_number(self):
        csv = "Query,Clicks,Impressions,Position\nPapier,10,20,5\npapier,1,20,5\n"
        with self.assertRaisesRegex(ValueError, "CSV-regel 3"):
            import_rows("keywords", csv, URL)

    def test_import_row_limit_is_enforced(self):
        data = "Query,Clicks,Impressions,Position\n" + "".join(f"term {i},1,2,3\n" for i in range(2001))
        with self.assertRaisesRegex(ValueError, "2.000 regels"):
            import_rows("keywords", data, URL)

    def test_gzip_limit_is_checked_after_decompression(self):
        data = gzip.compress(b"<urlset>" + b" " * XML_LIMIT + b"</urlset>")
        with self.assertRaisesRegex(FetchError, "overschrijdt de limiet"):
            sitemap_entries(data)
