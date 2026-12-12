"""Small, robots-aware technical SEO crawl for one site."""
import fnmatch
import gzip
import io
import json
import re
import sys
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree

from audit import NETWORK_ERRORS, absolute_http, analyze_page, decode
from fetcher import FetchError, fetch, normalize_url
from audit_report import add_issue, report_findings

PAGE_LIMITS = (12, 25, 50)
DEFAULT_PAGE_LIMIT = 25
SITEMAP_LIMIT = 5
XML_LIMIT = 1024 * 1024
ROBOTS_LIMIT = 512 * 1024
HTML = "text/html, application/xhtml+xml;q=0.9"
SITEMAP_NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"


def origin(url):
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def site_host(url):
    return urlsplit(url).hostname.removeprefix("www.")


def target_url(base, href):
    absolute = absolute_http(base, href)
    if absolute is None:
        return None
    try:
        return normalize_url(absolute)
    except FetchError:
        return None


def robots_rules(text):
    groups = []
    sitemaps = []
    agents, rules = [], []
    for line in text.splitlines():
        field, _, value = line.split("#", 1)[0].partition(":")
        field, value = field.strip().lower(), value.strip()
        if field == "sitemap" and value:
            sitemaps.append(value)
        elif field == "user-agent" and value:
            if rules:
                groups.append((agents, rules))
                agents, rules = [], []
            agents.append(value.lower())
        elif agents and field in {"allow", "disallow"}:
            rules.append((field, value))
    groups.append((agents, rules))
    specific = [rules for agents, rules in groups if "ha-seo" in agents]
    selected = specific if specific else [rules for agents, rules in groups if "*" in agents]
    return [rule for rules in selected for rule in rules if rule[1]], sitemaps


def rule_matches(target, pattern):
    # Normalize ASCII percent escapes without decoding reserved URL separators.
    def normalize(value):
        def escape(match):
            char = chr(int(match[0][1:], 16))
            return char if char.isascii() and (char.isalnum() or char in "-._~") else match[0].upper()
        return re.sub(r"%[a-fA-F0-9]{2}", escape, value)
    end = pattern.endswith("$")
    pattern = normalize(pattern.removesuffix("$") if end else pattern)
    pattern = re.sub(r"[?\[\]]", lambda m: "[" + m[0] + "]", pattern)
    return fnmatch.fnmatchcase(normalize(target), pattern + ("" if end else "*"))


class RobotsBlocked(FetchError):
    pass


class Crawl:
    def __init__(self, url, request, deadline):
        self.host = site_host(url)
        self.request = request
        self.deadline = deadline
        self.robots = {}

    def scope(self, url):
        if site_host(url) != self.host:
            raise FetchError("Doorverwijzing naar een ander domein overgeslagen.")

    def robots_for(self, url):
        base = origin(url)
        if base not in self.robots:
            try:
                response = self.request(base + "/robots.txt", "text/plain", ROBOTS_LIMIT, guard=self.scope)
            except NETWORK_ERRORS:
                record = (False, [], [])
            else:
                mime = response.headers["Content-Type"].split(";")[0].strip().lower()
                if response.status == 200 and mime == "text/plain":
                    rules, sitemaps = robots_rules(decode(response))
                    record = (True, rules, [target_url(response.url, item) for item in sitemaps])
                else:
                    record = (response.status in {404, 410}, [], [])
            self.robots[base] = record
        return self.robots[base]

    def allow_page(self, url):
        self.scope(url)
        if time.monotonic() >= self.deadline:
            raise FetchError("Tijdslimiet bereikt.")
        readable, rules, _ = self.robots_for(url)
        if not readable:
            raise RobotsBlocked("robots.txt was niet betrouwbaar leesbaar. Pagina overgeslagen.")
        parts = urlsplit(url)
        target = parts.path + ("?" + parts.query if parts.query else "")
        matches = [(len(pattern.replace("*", "").removesuffix("$")), kind == "allow")
                   for kind, pattern in rules if rule_matches(target, pattern)]
        if matches and not max(matches)[1]:
            raise RobotsBlocked("Geblokkeerd voor HA SEO in robots.txt.")

    def sitemaps(self, base):
        _, _, declared = self.robots_for(base)
        queue = deque(item for item in declared if item and site_host(item) == self.host)
        fallback = urljoin(base, "/sitemap.xml")
        if not queue:
            queue.append(fallback)
        seen, pages, files = set(), [], []
        while queue and len(seen) < SITEMAP_LIMIT and time.monotonic() < self.deadline:
            url = queue.popleft()
            if url in seen:
                continue
            seen.add(url)
            try:
                response = self.request(url, "application/xml, text/xml, */*;q=0.1", XML_LIMIT, guard=self.scope)
                if response.status != 200:
                    raise FetchError(f"HTTP {response.status}")
                kind, addresses = sitemap_entries(response.body)
            except (*NETWORK_ERRORS, EOFError, ElementTree.ParseError) as error:
                detail = str(error) if isinstance(error, FetchError) else "XML niet leesbaar"
                files.append({"url": url, "status": "warning", "detail": detail})
                if url != fallback and not queue and fallback not in seen and not pages:
                    queue.append(fallback)
                continue
            files.append({"url": response.url, "status": "ok",
                          "detail": f"{len(addresses)} {'sitemaps' if kind == 'sitemapindex' else 'pagina-URL’s'} in het bestand"})
            for item in addresses:
                target = target_url(response.url, item)
                if not target or site_host(target) != self.host:
                    continue
                if kind == "sitemapindex":
                    if len(queue) < 50:
                        queue.append(target)
                elif len(pages) < 100:
                    pages.append(target)
        return files, list(dict.fromkeys(pages))

    def page(self, url, source):
        row = {"url": url, "source": source, "issues": [], "status": "unknown"}
        try:
            self.allow_page(url)
            start = time.monotonic()
            response = self.request(url, HTML, guard=self.allow_page)
        except RobotsBlocked as error:
            row.update(status="blocked", detail=str(error))
            return row, []
        except NETWORK_ERRORS as error:
            row.update(detail=str(error) if isinstance(error, FetchError) else "DNS-, TLS- of verbindingsfout.")
            return row, []

        row.update(final_url=response.url, http_status=response.status, redirects=response.redirects,
                   response_ms=round((time.monotonic() - start) * 1000), html_bytes=len(response.body))
        if response.status in {404, 410}:
            row.update(status="missing", detail=f"HTTP {response.status}")
            return row, []
        if not 200 <= response.status < 300:
            row.update(detail=f"HTTP {response.status}")
            return row, []
        if response.headers["Content-Type"].split(";")[0].strip().lower() not in {"text/html", "application/xhtml+xml"}:
            row.update(status="other", detail="Geen HTML-pagina.")
            return row, []

        def add(key, title, status, detail):
            if status in {"error", "warning"}:
                row["issues"].append({"key": key, "title": title, "status": status, "detail": detail})

        metadata, links = analyze_page(response, add)
        row.update(status="html", **metadata)
        if not response.url.startswith("https:"):
            add_issue(row, "https", "warning", "De uiteindelijke URL gebruikt HTTP.")
        if row["response_ms"] >= 2000:
            add_issue(row, "slow_html", "info", f"HTML opgehaald in {row['response_ms']} ms.")
        if row["html_bytes"] >= 500_000:
            add_issue(row, "large_html", "info", f"HTML-document is {round(row['html_bytes'] / 1024)} KiB.")
        if response.redirects > 1:
            row["issues"].append({"key": "redirects", "title": "Redirectketen", "status": "warning",
                                  "detail": f"Deze URL verwijst {response.redirects} keer door."})
        return row, links


def sitemap_entries(body):
    if body.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=io.BytesIO(body)) as stream:
            body = stream.read(XML_LIMIT + 1)
    if len(body) > XML_LIMIT or b"\0" in body or re.search(rb"<!\s*(DOCTYPE|ENTITY)\b", body, re.I):
        raise FetchError("XML overschrijdt de limiet of gebruikt een niet-ondersteund formaat.")
    root = ElementTree.fromstring(body)
    tag = root.tag.removeprefix(SITEMAP_NS)
    if tag not in {"urlset", "sitemapindex"}:
        raise FetchError("Geen geldige XML-sitemap.")
    namespace = SITEMAP_NS if root.tag.startswith(SITEMAP_NS) else ""
    entry = "url" if tag == "urlset" else "sitemap"
    return tag, [value.text.strip() for value in root.findall(f"{namespace}{entry}/{namespace}loc") if value.text]


def technical_audit(url, request=fetch, *, page_limit=DEFAULT_PAGE_LIMIT):
    if type(page_limit) is not int or page_limit not in PAGE_LIMITS:
        raise ValueError("Kies een geldige crawllimiet.")
    deadline = time.monotonic() + {12: 25, 25: 45, 50: 70}[page_limit]
    crawl = Crawl(url, request, deadline)
    started = datetime.now(timezone.utc).isoformat()
    first, links = crawl.page(url, None)
    base = first.get("final_url", url)
    files, mapped = crawl.sitemaps(base)
    rows = [first]
    visited = {url, base}
    queue = deque()
    scheduled = set(visited)
    sources = {}
    edges = defaultdict(set)

    def discover(addresses, source):
        for item in addresses:
            target = target_url(base, item)
            if (not target or site_host(target) != crawl.host or urlsplit(target).query):
                continue
            if source and (target in scheduled or len(scheduled) < 500) and source != target:
                sources.setdefault(target, source)
                edges[source].add(target)
            if target not in scheduled and len(scheduled) < 500:
                scheduled.add(target)
                queue.append(target)

    discover(links[:4], base)
    discover(mapped[:4], None)
    discover(links[4:], base)
    discover(mapped[4:], None)
    while queue and len(rows) < page_limit and time.monotonic() < deadline:
        target = queue.popleft()
        if target in visited:
            continue
        row, links = crawl.page(target, sources.get(target))
        rows.append(row)
        visited.update((target, row.get("final_url", target)))
        discover(links, row.get("final_url", target))

    for row in rows:
        row["source"] = sources.get(row["url"])
    unique = {row["final_url"]: row for row in rows if row["status"] == "html"}
    duplicates = []
    for key, label in (("title", "Paginatitel"), ("description", "Meta description")):
        values = defaultdict(list)
        for final_url, row in unique.items():
            if row[key]:
                values[row[key].casefold()].append(final_url)
        duplicates.extend({"key": "duplicate_" + key, "label": label, "value": unique[urls[0]][key], "urls": urls}
                          for urls in values.values() if len(urls) > 1)
    groups, summary = report_findings(rows, files, duplicates, edges, mapped, base)
    return {
        "kind": "site", "url": url, "checked_at": started, "score": None, "rows": rows,
        "status": "complete" if unique else "incomplete", "sitemaps": files, "duplicates": duplicates,
        "limit": page_limit, "limited": bool(queue) or len(scheduled) >= 500 or time.monotonic() >= deadline,
        "issue_groups": groups, "issue_summary": summary,
        "sitemap_sample": len(mapped), "checks": [],
    }


if __name__ == "__main__":
    print(json.dumps(technical_audit(sys.argv[1], page_limit=int(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_PAGE_LIMIT), ensure_ascii=True))
