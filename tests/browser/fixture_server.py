"""Serve the real application with deterministic audit sources for browser tests."""
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ha_seo"))

from fetcher import Response
from server import Server, Store
from site_audit import technical_audit

URL = "https://example.com/"
HTML = b"""<!doctype html><html lang="nl"><head><title>Voorbeeldwinkel</title>
<meta name=description content="Zoek in de winkel"><meta name=viewport content="width=device-width">
<link rel=canonical href="/"></head><body><h1>Voorbeeldwinkel</h1>
<a href="/verdwenen">Verdwenen artikel</a></body></html>"""


def request_fixture(url, *_args, guard):
    guard(url)
    status, content_type, body = {
        URL: (200, "text/html", HTML),
        URL + "robots.txt": (200, "text/plain", b"User-agent: *\n"),
        URL + "sitemap.xml": (200, "text/xml", b"<urlset><url><loc>https://example.com/</loc></url></urlset>"),
        URL + "verdwenen": (404, "text/html", b""),
    }[url]
    return Response(url, status, {"Content-Type": content_type, "X-Robots-Tag": ""}, body, 0)


def audit_fixture(url, kind="site", page_limit=25):
    assert url == URL and kind == "site"
    return technical_audit(url, request_fixture, page_limit=page_limit)


def google_fixture(host, path, *, token=None, data=None, json_body=None):
    if host == "oauth2.googleapis.com":
        if data["grant_type"] == "authorization_code":
            assert data["code"] == "fixture-code"
            assert data["redirect_uri"] == "http://127.0.0.1:8099"
            return {"scope": "https://www.googleapis.com/auth/webmasters.readonly", "refresh_token": "test-refresh-token"}
        assert data["refresh_token"] == "test-refresh-token"
        return {"access_token": "fixture-token"}
    assert token == "fixture-token"
    if path == "/webmasters/v3/sites":
        return {"siteEntry": [{"siteUrl": "sc-domain:example.com", "permissionLevel": "siteFullUser"}]}
    assert path == "/webmasters/v3/sites/sc-domain%3Aexample.com/searchAnalytics/query"
    dimension = json_body["dimensions"]
    row = {"clicks": 10, "impressions": 100, "ctr": 0.1, "position": 3.5}
    if dimension:
        row["keys"] = [{"query": "wc papier", "page": URL, "date": json_body["startDate"]}[dimension[0]]]
    return {"rows": [row]}


def backlinks_fixture(credentials, endpoint, query):
    assert credentials == {"login": "fixture@example.com", "password": "fixture-password"}
    assert query["target"] == "example.com"
    if endpoint == "summary":
        return {"backlinks": 12, "referring_domains": 3, "rank": 20}
    assert endpoint == "backlinks" and query["offset"] == 0
    return {"total_count": 1, "items": [{
        "url_from": "https://news.example.org/vermelding", "url_to": URL, "anchor": "Testlink",
        "domain_from": "news.example.org", "rank": 12, "dofollow": True, "is_lost": False,
    }]}


def main():
    with tempfile.TemporaryDirectory() as directory:
        store = Store(Path(directory) / "sites.db")
        store.add("Voorbeeldwinkel", URL)
        with (patch("server.run_audit", audit_fixture), patch("search_console.request_google", google_fixture),
              patch("backlinks_provider.request_data", backlinks_fixture)):
            with Server(("127.0.0.1", 8099), store, "127.0.0.1", True) as server:
                server.serve_forever()


if __name__ == "__main__":
    main()
