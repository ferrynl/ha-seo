"""Import local SEO snapshots without fetching URLs from the supplied data."""
import csv
import io
import math
import unicodedata
from collections import Counter
from urllib.parse import urlsplit

from fetcher import normalize_url

ALIASES = {
    "query": {"query", "queries", "top queries", "zoekopdracht", "zoekopdrachten",
              "meest voorkomende zoekopdrachten"},
    "clicks": {"clicks", "klikken"},
    "impressions": {"impressions", "vertoningen"},
    "position": {"position", "average position", "positie", "gemiddelde positie"},
    "source": {"source", "source url", "source page url", "bron", "bron-url"},
    "target": {"target", "target url", "target page url", "destination url", "bestemming", "doel-url"},
    "anchor": {"anchor", "anchor text", "ankertekst"},
}


def header(value):
    return " ".join(unicodedata.normalize("NFKC", value).strip().lower().split())


def number(value, decimal=False):
    value = value.strip().replace("\u00a0", "").replace("\u202f", "")
    if decimal:
        value = value.replace(",", ".")
    result = float(value) if decimal else int(value)
    if not math.isfinite(result) or not 0 <= result <= 10**12:
        raise ValueError
    return result


def import_rows(kind, content, site):
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Kies een CSV-bestand met gegevens.")
    content = content.lstrip("\ufeff")
    required = ("query", "clicks", "impressions", "position") if kind == "keywords" else ("source", "target")
    try:
        split = csv.Sniffer().sniff(content.splitlines()[0], delimiters=",;\t")
        reader = csv.reader(io.StringIO(content), split, strict=True)
        headings = [header(value) for value in next(reader)]
    except (csv.Error, StopIteration) as error:
        raise ValueError("De CSV-kolommen konden niet worden gelezen.") from error
    indices = {name: index for name in (*required, "anchor")
               for index, value in enumerate(headings) if value in ALIASES[name]}
    if not all(name in indices for name in required):
        expected = "Query, Clicks, Impressions, Position" if kind == "keywords" else "Source URL, Target URL"
        raise ValueError(f"Vereiste CSV-kolommen ontbreken: {expected}.")

    output = {}
    site_host = urlsplit(site).hostname.removeprefix("www.")
    try:
        for line_num, row in enumerate(reader, 2):
            if line_num > 2001:
                raise ValueError("De CSV bevat meer dan 2.000 regels.")
            if not any(item.strip() for item in row):
                continue
            try:
                def get(name):
                    return row[indices[name]].strip() if name in indices else ""
                if kind == "keywords":
                    query = get("query")
                    clicks, impressions = number(get("clicks")), number(get("impressions"))
                    position = number(get("position"), decimal=True)
                    if not query or len(query) > 500 or clicks > impressions or query.casefold() in output:
                        raise ValueError
                    output[query.casefold()] = {"query": query, "clicks": clicks, "impressions": impressions,
                                               "position": position or None}
                else:
                    source, target = normalize_url(get("source")), normalize_url(get("target"))
                    source_host = urlsplit(source).hostname
                    target_host = urlsplit(target).hostname
                    if source_host.removeprefix("www.") == site_host or target_host.removeprefix("www.") != site_host:
                        raise ValueError
                    output.setdefault((source, target), {"source": source, "target": target,
                                                         "host": source_host, "anchor": get("anchor")[:500]})
            except (ValueError, IndexError, OverflowError) as error:
                raise ValueError(f"Controleer de gegevens in CSV-regel {line_num}.") from error
    except csv.Error as error:
        raise ValueError("De CSV bevat een ongeldige regel.") from error
    if not output:
        raise ValueError("De CSV bevat geen gegevensrijen.")
    return list(output.values())


def present_snapshot(kind, current, previous):
    rows = current["rows"]
    if kind == "keywords":
        metrics = {
            "clicks": sum(row["clicks"] for row in rows),
            "impressions": sum(row["impressions"] for row in rows),
        }
        old = {row["query"].casefold(): row["position"] for row in previous["rows"]} if previous else {}
        ranked = sorted(rows, key=lambda row: (-row["clicks"], -row["impressions"], row["query"]))
        ranked = [{**row, "previous_position": old.get(row["query"].casefold())} for row in ranked]
    else:
        hosts = Counter(row["host"] for row in rows)
        anchors = Counter(row["anchor"] for row in rows if row["anchor"])
        keys = {(row["source"], row["target"]) for row in rows}
        old = {(row["source"], row["target"]) for row in previous["rows"]} if previous else set()
        metrics = {"backlinks": len(rows), "hosts": len(hosts), "new": len(keys - old) if previous else None,
                   "absent": len(old - keys) if previous else None, "anchors": anchors.most_common(10),
                   "referring_hosts": hosts.most_common(10)}
        ranked = sorted(rows, key=lambda row: (row["host"], row["source"], row["target"]))
        ranked = [{**row, "new": (row["source"], row["target"]) not in old} if previous else row for row in ranked]
    return {**current, "rows": ranked, "metrics": metrics,
            "previous_date": previous["date"] if previous else None}
