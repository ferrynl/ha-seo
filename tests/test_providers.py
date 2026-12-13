import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ha_seo"))

import backlinks_provider
import search_console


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

    def test_backlinks_paginate_and_report_index_limit(self):
        requests = []

        def provider(credentials, endpoint, query):
            self.assertEqual(query["target"], "example.com")
            self.assertEqual(query["backlinks_status_type"], "lost")
            if endpoint == "summary":
                return {"backlinks": 20, "referring_domains": 10}
            requests.append(query["offset"])
            offset = query["offset"]
            return {"total_count": 10, "items": [{
                "url_from": f"https://news.example.org/{offset + i}", "url_to": "https://example.com/",
                "is_lost": True, "links_count": 3,
            } for i in range(2)]}

        with patch("backlinks_provider.request_data", provider), patch("backlinks_provider.PAGE_SIZE", 2):
            report = backlinks_provider.backlink_report({}, "https://www.example.com/over/", 4, "lost")
        self.assertEqual(requests, [0, 2])
        self.assertEqual(report["total"], 10)
        self.assertTrue(report["limited"])
        self.assertEqual(len(report["rows"]), 4)
        self.assertEqual(report["metrics"]["referring_domains"], 10)
        self.assertTrue(report["rows"][-1]["lost"])
