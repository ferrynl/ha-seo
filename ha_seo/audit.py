"""On-page SEO audit for a single HTML document."""
import codecs
import http.client
import json
import re
import sys
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urldefrag, urljoin, urlsplit

from fetcher import FetchError, fetch

NETWORK_ERRORS = (FetchError, OSError, http.client.HTTPException)
NOINDEX = re.compile(r"(?:^|[\s,:])(?:noindex|none)(?:$|[\s,])", re.I)


def clean(value, size=400):
    return " ".join(value.split())[:size]


def decode(response, html=False):
    content_type = response.headers["Content-Type"]
    charset = re.search(r'charset\s*=\s*["\']?([\w.-]+)', content_type, re.I)
    if html and not charset:
        head = response.body[:1024].decode("ascii", "ignore")
        charset = re.search(r'<meta\b[^>]*?\bcharset\s*=\s*["\']?([\w.-]+)', head, re.I)
    try:
        encoding = "utf-8-sig" if not charset else codecs.lookup(charset[1]).name
        return response.body.decode(encoding, errors="replace")
    except (LookupError, UnicodeError):
        return response.body.decode("utf-8", errors="replace")


class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = []
        self.description = []
        self.headings = []
        self.canonicals = []
        self.robots = []
        self.links = []
        self.resources = []
        self.alternates = []
        self.structured_scripts = []
        self.structured_open = False
        self.viewport = False
        self.lang = ""
        self.base = ""
        self.images = 0
        self.missing_alt = 0
        self.title_open = False
        self.heading_open = False
        self.in_body = False
        self.inert = []

    def handle_starttag(self, tag, attributes):
        attrs = {key: value or "" for key, value in attributes}
        if not self.inert and tag in {"img", "script", "iframe", "audio", "video", "source"} and attrs.get("src"):
            self.resources.append(attrs["src"])
        if tag in {"template", "script", "style"}:
            if not self.inert and tag == "script" and attrs.get("type", "").lower() == "application/ld+json":
                self.structured_scripts.append([])
                self.structured_open = True
            self.inert.append(tag)
        if self.inert:
            return
        if tag == "body":
            self.in_body = True
        elif tag == "html":
            self.lang = clean(attrs.get("lang", ""))
        elif tag == "title" and not self.in_body:
            self.title_open = True
        elif tag == "h1":
            self.headings.append("")
            self.heading_open = True
        elif tag == "meta" and not self.in_body:
            name = attrs.get("name", "").lower()
            content = attrs.get("content", "")
            if name == "description":
                self.description.append(clean(content))
            elif name == "viewport":
                self.viewport |= bool(content.strip())
            elif name in {"robots", "googlebot"}:
                self.robots.append(content)
        elif tag == "base" and not self.in_body and not self.base:
            self.base = attrs.get("href", "")
        elif tag == "link" and not self.in_body:
            relations = attrs.get("rel", "").lower().split()
            href = attrs.get("href", "")
            if "canonical" in relations:
                self.canonicals.append(href)
            if "alternate" in relations and attrs.get("hreflang"):
                self.alternates.append((attrs["hreflang"].strip().lower(), href))
            if "stylesheet" in relations and href:
                self.resources.append(href)
        elif tag == "a" and attrs.get("href"):
            self.links.append(attrs["href"])
        elif tag == "img":
            self.images += 1
            self.missing_alt += "alt" not in attrs

    def handle_endtag(self, tag):
        if self.inert:
            if tag == self.inert[-1]:
                self.inert.pop()
                if tag == "script":
                    self.structured_open = False
            return
        if tag == "title":
            self.title_open = False
        elif tag == "h1":
            self.heading_open = False

    def handle_startendtag(self, tag, attributes):
        self.handle_starttag(tag, attributes)
        self.handle_endtag(tag)

    def handle_data(self, data):
        if self.structured_open:
            self.structured_scripts[-1].append(data)
        if self.inert:
            return
        if self.title_open:
            self.title.append(data)
        if self.heading_open:
            self.headings[-1] += data


def absolute_http(base, link):
    if not link.strip():
        return None
    try:
        target = urldefrag(urljoin(base, link.strip()))[0]
        parts = urlsplit(target)
        if parts.scheme in {"http", "https"} and parts.hostname and not parts.username:
            return target
    except ValueError:
        pass
    return None


def add_extended_checks(page, response, base, title, description, add):
    if len(title) > 65:
        add("title_length", "Lange paginatitel", "warning", f"{len(title)} tekens. Zoekresultaten kunnen lange titels inkorten.")
    if len(description) > 160:
        add("description_length", "Lange meta description", "warning",
            f"{len(description)} tekens. Zoekresultaten kunnen een korter fragment tonen.")
    if not page.viewport:
        add("viewport", "Viewport", "warning", "Geen viewport-meta-tag aangetroffen.")
    mixed = {url for raw in page.resources if (url := absolute_http(base, raw)) and url.startswith("http:")}
    if response.url.startswith("https:") and mixed:
        add("mixed", "Onbeveiligde bronnen", "warning", f"{len(mixed)} unieke bronnen gebruiken HTTP.")

    alternates = {}
    invalid = 0
    for language, href in page.alternates:
        if not re.fullmatch(r"x-default|[a-z]{2,3}(?:-[a-z]{4})?(?:-[a-z]{2}|-[0-9]{3})?", language):
            invalid += 1
        elif not (url := absolute_http(base, href)) or language in alternates:
            invalid += 1
        else:
            alternates[language] = url
    if invalid:
        add("hreflang", "Hreflang", "warning", f"{invalid} ongeldige of dubbel opgegeven taalverwijzingen.")

    invalid_json = 0
    for script in page.structured_scripts:
        try:
            value = json.loads("".join(script))
        except (ValueError, RecursionError):
            invalid_json += 1
        else:
            invalid_json += not isinstance(value, (dict, list))
    if invalid_json:
        add("jsonld", "JSON-LD", "warning", f"{invalid_json} JSON-LD-blokken zijn ongeldig.")
    return {"hreflang_count": len(alternates), "jsonld_count": len(page.structured_scripts) - invalid_json}


def analyze_page(response, add):
    page = Page()
    page.feed(decode(response, html=True))
    page.close()
    title = clean("".join(page.title))
    add("title", "Paginatitel", "ok" if title else "error", title or "Paginatitel ontbreekt.")
    description = page.description[0] if page.description else ""
    desc_status = "ok" if description and len(page.description) == 1 else "warning"
    add("description", "Meta description", desc_status,
        description if desc_status == "ok" else (
            "Meerdere meta descriptions gevonden." if len(page.description) > 1 else "Meta description ontbreekt."
        ))
    single_heading = len(page.headings) == 1 and bool(clean(page.headings[0]))
    heading_detail = clean(page.headings[0]) if single_heading else f"{len(page.headings)} H1-koppen gevonden. Gebruik één duidelijke hoofdkop."
    add("heading", "Hoofdkop (H1)", "ok" if single_heading else "warning", heading_detail)
    base = absolute_http(response.url, page.base) or response.url
    canonical = absolute_http(base, page.canonicals[0]) if len(page.canonicals) == 1 else None
    canonical_status = "ok" if canonical == response.url else "warning"
    canonical_detail = (canonical if canonical_status == "ok" else
                        f"Canonical verwijst naar {clean(canonical, 500)}" if canonical else
                        "Geen eenduidige, geldige canonical gevonden.")
    add("canonical", "Canonical URL", canonical_status, canonical_detail)
    directives = page.robots + [response.headers["X-Robots-Tag"]]
    noindex = any(NOINDEX.search(directive) for directive in directives)
    add("index", "Indexeringsinstructies", "warning" if noindex else "ok",
        "Een noindex- of none-instructie is aangetroffen." if noindex else "Geen noindex- of none-instructie aangetroffen in HTML of headers.")
    add("lang", "Paginataal", "ok" if page.lang else "warning", page.lang or "Het lang-attribuut op HTML ontbreekt.")
    add("alt", "Alt-attributen", "warning" if page.missing_alt else "ok",
        f"{page.missing_alt} van {page.images} afbeeldingen zonder alt-attribuut. Lege alt-tekst is toegestaan voor decoratieve afbeeldingen.")
    hostname = urlsplit(response.url).hostname
    targets = dict.fromkeys(target for href in page.links if (target := absolute_http(base, href)))
    internal = sum(urlsplit(target).hostname == hostname for target in targets)
    add("links", "Links op deze pagina", "info",
        f"{internal} uniek intern en {len(targets) - internal} uniek uitgaand, ingedeeld op hostnaam.")
    extended = add_extended_checks(page, response, base, title, description, add)
    return {"title": title, "description": description, "canonical": canonical, **extended}, list(targets)


def add_robots(response, add, request):
    root = urljoin(response.url, "/robots.txt")
    try:
        robots = request(root, "text/plain", 512 * 1024)
    except NETWORK_ERRORS:
        add("robots", "robots.txt", "info", "robots.txt kon niet worden gecontroleerd.")
        return
    if robots.status == 200 and robots.headers["Content-Type"].lower().startswith("text/plain"):
        sitemaps = []
        for line in decode(robots).splitlines():
            field, _, value = line.split("#", 1)[0].partition(":")
            if field.strip().lower() == "sitemap" and absolute_http(robots.url, value):
                sitemaps.append(value.strip())
        add("robots", "robots.txt", "info", "robots.txt is bereikbaar.")
        add("sitemap", "Sitemapverwijzingen", "info",
            f"{len(set(sitemaps))} unieke verwijzingen in robots.txt. Gebruik Site-audit om de XML te controleren.")
    else:
        add("robots", "robots.txt", "info", f"Geen tekstbestand ontvangen (HTTP {robots.status}).")


def audit(url, request=fetch):
    start = time.monotonic()
    report = {"url": url, "checked_at": datetime.now(timezone.utc).isoformat(),
              "checks": [], "score": None, "status": "incomplete"}

    def add(key, title, status, detail):
        report["checks"].append({"key": key, "title": title, "status": status, "detail": detail})

    try:
        response = request(url, "text/html, application/xhtml+xml;q=0.9")
    except NETWORK_ERRORS as error:
        detail = str(error) if isinstance(error, FetchError) else "De aanvraag mislukte door DNS, TLS of een verbindingsfout."
        add("http", "Bereikbaarheid", "error", detail)
        return report

    elapsed = round((time.monotonic() - start) * 1000)
    report.update(final_url=response.url, http_status=response.status, response_ms=elapsed)
    http_ok = 200 <= response.status < 300
    add("http", "Bereikbaarheid", "ok" if http_ok else "error",
        f"HTTP {response.status} · {response.redirects} redirects · {elapsed} ms voor het ophalen van de HTML.")
    if not http_ok:
        return report
    if response.headers["Content-Type"].split(";")[0].strip().lower() not in {"text/html", "application/xhtml+xml"}:
        add("html", "HTML-pagina", "error", "De server leverde geen HTML-document.")
        return report
    secure = urlsplit(response.url).scheme == "https"
    add("https", "HTTPS", "ok" if secure else "warning", "Eind-URL gebruikt HTTPS." if secure else "Eind-URL gebruikt HTTP.")
    analyze_page(response, add)
    add_robots(response, add, request)
    graded = [row for row in report["checks"] if row["status"] != "info"]
    report["score"] = round(100 * sum(row["status"] == "ok" for row in graded) / len(graded))
    report["status"] = "complete"
    return report


if __name__ == "__main__":
    print(json.dumps(audit(sys.argv[1]), ensure_ascii=True))
