"""On-demand referring-domain lookup using CrawlGraph's Common Crawl index."""
import http.client
import json
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

LIMITS = (1000, 5000, 10000)


class BacklinksError(Exception):
    pass


def credentials_from(data):
    key = data.get("key")
    if not isinstance(key, str) or not re.fullmatch(r"cg_live_[A-Za-z0-9_-]{10,100}", key.strip()):
        raise ValueError("Vul een geldige CrawlGraph API-sleutel in.")
    return {"key": key.strip()}


def request_data(credentials, query):
    conn = http.client.HTTPSConnection("crawlgraph.com", timeout=30)
    try:
        conn.request("POST", "/api/v1/backlinks", json.dumps(query).encode(),
                     {"Authorization": "Bearer " + credentials["key"], "Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status in (401, 403):
            raise BacklinksError("CrawlGraph weigert toegang. Controleer je API-sleutel.")
        if response.status == 429:
            raise BacklinksError("De CrawlGraph-limiet is bereikt. Controleer je maandquotum en probeer later opnieuw.")
        if response.status != 200:
            raise BacklinksError(f"CrawlGraph antwoordt met HTTP {response.status}.")
        body = response.read(4 * 1024 * 1024 + 1)
        if len(body) > 4 * 1024 * 1024:
            raise BacklinksError("Het CrawlGraph-antwoord is te groot.")
        return json.loads(body)
    except (OSError, http.client.HTTPException, UnicodeError, ValueError):
        raise BacklinksError("CrawlGraph is tijdelijk onbereikbaar of gaf een ongeldig antwoord.") from None
    finally:
        conn.close()


def backlink_report(credentials, url, limit):
    domain = urlsplit(url).hostname.removeprefix("www.")
    data = request_data(credentials, {"domain": domain, "limit": limit, "sort": "authority"})
    if (not isinstance(data, dict) or type(data.get("total_linking_domains")) is not int
            or data["total_linking_domains"] < 0 or not isinstance(data.get("results"), list)
            or not isinstance(data.get("release_id"), str)):
        raise BacklinksError("CrawlGraph gaf geen geldig domeinrapport terug.")
    domains = {}
    for item in data["results"]:
        if not isinstance(item, dict) or not isinstance(item.get("linking_domain"), str):
            raise BacklinksError("CrawlGraph gaf een ongeldige verwijzende domeinrij terug.")
        host = item["linking_domain"]
        domains[host] = {"domain": host, "hosts": item.get("num_hosts"),
                         "authority": item.get("cg_authority"), "rank": item.get("cg_rank")}
    return {"source": "CrawlGraph", "target": domain, "release": data["release_id"],
            "date": datetime.now(timezone.utc).isoformat(), "total": data["total_linking_domains"],
            "limited": data["total_linking_domains"] > len(domains), "rows": list(domains.values())}
