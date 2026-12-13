import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ha_seo"))

import backlinks_provider
import search_console
from search_data import import_rows


class ProviderTest(unittest.TestCase):
    def test_keywords_paginate_and_use_separate_totals(self):
        requests = []

        def google(host, path, *, token, json_body):
            dimensions = json_body["dimensions"]
            row = {"clicks": 2, "impressions": 10, "position": 3, "ctr": 0.2}
            if not dimensions:
                return {"rows": [{**row, "clicks": 9}]}
            if dimensions != ["query"]:
                return {}
            offset = json_body["startRow"]
            requests.append(offset)
            labels = {0: ["papier", "rollen"], 2: ["rollen", "aanbieding"], 4: []}
            return {"rows": [{**row, "keys": [label]} for label in labels[offset]]}

        with (patch("search_console.request_google", google), patch("search_console.KEYWORD_PAGE_SIZE", 2),
              patch("search_console.KEYWORD_LIMIT", 6)):
            report = search_console.performance("token", "sc-domain:example.com", 28)
        self.assertEqual(requests, [0, 2, 4])
        self.assertEqual([row["label"] for row in report["queries"]], ["papier", "rollen", "aanbieding"])
        self.assertEqual(report["totals"]["clicks"], 9)
        self.assertFalse(report["queries_limited"])

    def test_crawlgraph_uses_one_call_and_preserves_index_release(self):
        payload = {"total_linking_domains": 42, "release_id": "cc-main-fixture",
                   "results": [{"linking_domain": "news.example.org", "num_hosts": 3,
                                "cg_authority": 60, "cg_rank": 123}]}
        with patch("backlinks_provider.request_data", return_value=payload) as provider:
            report = backlinks_provider.backlink_report({}, "https://www.example.com/over/", 1000)
        provider.assert_called_once_with({}, {"domain": "example.com", "limit": 1000, "sort": "authority"})
        self.assertEqual(report["release"], "cc-main-fixture")
        self.assertEqual(report["total"], 42)
        self.assertTrue(report["limited"])
        self.assertEqual(report["rows"][0]["authority"], 60)

    def test_google_accepts_large_backlink_exports_and_keeps_crawl_date(self):
        content = "Links,Last crawled\n" + "".join(
            f"https://news.example.org/{index},2026-12-09\n" for index in range(2100))
        rows = import_rows("backlinks", content, "https://example.com/", "google_latest")
        self.assertEqual(len(rows), 2100)
        self.assertEqual(rows[0]["last_crawled"], "2026-12-09")
        self.assertEqual(rows[0]["target"], "")
