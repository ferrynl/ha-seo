"""Group technical audit findings and compute coverage from observed URLs."""
from collections import defaultdict, deque

TOPICS = {
    "crawl": "Crawlbaarheid",
    "content": "On-page SEO",
    "links": "Interne links",
    "https": "HTTPS",
    "international": "Internationale SEO",
    "markup": "Gestructureerde data",
    "performance": "HTML-prestaties",
}
RULES = {
    "missing": ("crawl", "Kapotte URL", "Herstel de pagina of pas de verwijzende links en sitemap aan."),
    "server_error": ("crawl", "Serverfout", "Controleer de serverlog en herhaal de audit nadat de fout is opgelost."),
    "http_error": ("crawl", "URL kon niet worden gecontroleerd", "Controleer de HTTP-status, bereikbaarheid en toegangsregels."),
    "blocked": ("crawl", "Crawl geblokkeerd", "Controleer in robots.txt of de pagina bewust geblokkeerd wordt."),
    "sitemap": ("crawl", "Sitemap niet leesbaar", "Controleer de sitemap-URL, HTTP-status en geldigheid van de XML."),
    "sitemap_page": ("crawl", "Sitemap bevat een redirect of onbereikbare URL", "Neem de definitieve bereikbare URL op in de sitemap."),
    "sitemap_index": ("crawl", "Noindex-pagina in sitemap", "Verwijder de URL uit de sitemap als deze bewust niet indexeerbaar is."),
    "index": ("crawl", "Noindex-instructie", "Controleer of uitsluiting van indexering de bedoeling is."),
    "canonical": ("crawl", "Canonical controleren", "Controleer of de canonical naar de gewenste definitieve URL wijst."),
    "redirects": ("crawl", "Redirectketen", "Laat interne links direct naar de uiteindelijke URL wijzen."),
    "sitemap_only": ("links", "Alleen aangetroffen via sitemap", "Overweeg interne links naar belangrijke pagina’s. De audit kan beperkt zijn."),
    "deep": ("links", "Grote klikdiepte", "Link vanaf een pagina die dichter bij de startpagina ligt."),
    "title": ("content", "Paginatitel controleren", "Geef elke belangrijke pagina een unieke, beschrijvende titel."),
    "title_length": ("content", "Lange paginatitel", "Zet de onderscheidende woorden vooraan en kort de titel in waar mogelijk."),
    "description": ("content", "Meta description controleren", "Geef de pagina één korte, eigen omschrijving."),
    "description_length": ("content", "Lange meta description", "Maak de belangrijkste informatie eerder zichtbaar in de omschrijving."),
    "heading": ("content", "Hoofdkop controleren", "Geef de pagina een herkenbare hoofdkop die het onderwerp noemt."),
    "duplicate_title": ("content", "Dubbele paginatitels", "Maak titels onderscheidend, of behandel de pagina’s als duplicaten."),
    "duplicate_description": ("content", "Dubbele meta descriptions", "Schrijf per belangrijke pagina een eigen omschrijving."),
    "alt": ("content", "Alt-attributen ontbreken", "Voeg tekst toe aan informatieve afbeeldingen en een leeg alt-attribuut aan decoratieve afbeeldingen."),
    "viewport": ("content", "Viewport ontbreekt", "Controleer de mobiele weergave en voeg een viewport-meta-tag toe."),
    "https": ("https", "Pagina zonder HTTPS", "Gebruik HTTPS voor de definitieve URL en werk interne links bij."),
    "mixed": ("https", "Onbeveiligde bronnen op HTTPS-pagina", "Vervang HTTP-bronnen door werkende HTTPS-URL’s."),
    "lang": ("international", "Paginataal ontbreekt", "Geef de hoofdtaal op met het lang-attribuut."),
    "hreflang": ("international", "Ongeldige of dubbele hreflang", "Gebruik per taalcode één geldige doellink."),
    "jsonld": ("markup", "JSON-LD kan niet worden gelezen", "Corrigeer de JSON-LD-syntaxis en valideer het schema van het paginatype."),
    "slow_html": ("performance", "Langzame HTML-aanvraag", "Onderzoek de gemeten server- en downloadtijd, bijvoorbeeld met caching en serverprofilering."),
    "large_html": ("performance", "Groot HTML-document", "Verklein de HTML waar mogelijk, bijvoorbeeld door overbodige markup te verwijderen."),
}


def add_issue(row, key, severity, detail):
    row["issues"].append({"key": key, "title": RULES[key][1], "status": severity, "detail": detail})


def graph_metrics(rows, edges, start):
    redirects = {row["url"]: row.get("final_url", row["url"]) for row in rows}
    links = defaultdict(set)
    incoming = defaultdict(set)
    for source, targets in edges.items():
        for target in targets:
            destination = redirects.get(target, target)
            if source != destination:
                links[source].add(destination)
                incoming[destination].add(source)
    depths = {start: 0}
    queue = deque([start])
    while queue:
        source = queue.popleft()
        for target in sorted(links[source]):
            if target not in depths:
                depths[target] = depths[source] + 1
                queue.append(target)
    return links, incoming, depths


def report_findings(rows, files, duplicates, edges, mapped, start):
    links, incoming, depths = graph_metrics(rows, edges, start)
    in_sitemap = set(mapped)
    for row in rows:
        requested = row["url"]
        final = row.get("final_url", requested)
        row["depth"] = depths.get(final)
        row["incoming_count"] = len(incoming[final])
        row["outgoing_count"] = len(links[final])
        row["in_sitemap"] = requested in in_sitemap or final in in_sitemap
        status = row["status"]
        if status == "missing":
            row["source"] = row["source"] or next(iter(sorted(incoming[final])), None)
            add_issue(row, "missing", "error", row["detail"])
        elif status == "blocked":
            add_issue(row, "blocked", "info", row["detail"])
        elif status == "unknown":
            error = row.get("http_status", 0) >= 500
            add_issue(row, "server_error" if error else "http_error", "error" if error else "warning",
                      row.get("detail", "Geen bruikbare HTTP-respons."))
        if requested in in_sitemap and (row.get("redirects") or status == "missing"):
            add_issue(row, "sitemap_page", "warning", "Deze sitemap-URL verwijst door of bestaat niet.")
        if status != "html":
            continue
        if row["in_sitemap"] and any(issue["key"] == "index" for issue in row["issues"]):
            add_issue(row, "sitemap_index", "warning", "De XML-sitemap bevat een pagina met noindex.")
        if row["in_sitemap"] and final != start and row["depth"] is None:
            add_issue(row, "sitemap_only", "info", "Geen pad vanuit de startpagina aangetroffen binnen deze crawl.")
        if row["depth"] is not None and row["depth"] > 3:
            add_issue(row, "deep", "info", f"De kortste gevonden route is {row['depth']} klikken.")

    groups = {}
    priorities = {"error": 0, "warning": 1, "info": 2}

    def collect(key, severity, url):
        topic, title, fix = RULES[key]
        group = groups.setdefault(key, {"key": key, "topic": topic, "title": title, "fix": fix,
                                        "status": severity, "urls": set()})
        group["urls"].add(url)
        if priorities[severity] < priorities[group["status"]]:
            group["status"] = severity

    for row in rows:
        for issue in row["issues"]:
            collect(issue["key"], issue["status"], row.get("final_url", row["url"]))
    for item in files:
        if item["status"] != "ok":
            collect("sitemap", "warning", item["url"])
    for item in duplicates:
        for url in item["urls"]:
            collect(item["key"], "warning", url)
    for group in groups.values():
        group["urls"] = sorted(group["urls"])
    ordered = sorted(groups.values(), key=lambda row: (priorities[row["status"]], -len(row["urls"]), row["title"]))
    summary = {severity: sum(len(group["urls"]) for group in ordered if group["status"] == severity)
               for severity in priorities}
    return ordered, summary


def compare_findings(current, previous):
    """Only compare findings on URLs measured successfully in both crawls."""
    def measured(report):
        return {row.get("final_url", row["url"]) for row in report.get("rows", ())
                if row["status"] in {"html", "missing", "other"}}

    shared = measured(current) & measured(previous)
    if not shared:
        return None

    def findings(report):
        return {(group["key"], url) for group in report["issue_groups"] for url in group["urls"] if url in shared}

    latest, older = findings(current), findings(previous)
    return {"shared": len(shared), "added": len(latest - older), "removed": len(older - latest),
            "previous_date": previous.get("checked_at")}
