"""Read-only, on-demand access to the DataForSEO backlink index."""
import base64
import http.client
import json
from datetime import datetime, timezone
from urllib.parse import urlsplit

LIMITS = (1000, 5000, 10000)
STATUSES = ("live", "lost", "all")
PAGE_SIZE = 1000


class BacklinksError(Exception):
    pass


def credentials_from(data):
    login, password = data.get("login"), data.get("password")
    if (not isinstance(login, str) or not login.strip() or len(login) > 250 or ":" in login
            or not isinstance(password, str) or not password or len(password) > 512):
        raise ValueError("Vul je DataForSEO API-login en API-wachtwoord in.")
    return {"login": login.strip(), "password": password}


def request_data(credentials, endpoint, query):
    pair = credentials["login"] + ":" + credentials["password"]
    authorization = "Basic " + base64.b64encode(pair.encode()).decode("ascii")
    conn = http.client.HTTPSConnection("api.dataforseo.com", timeout=10)
    try:
        conn.request("POST", "/v3/backlinks/" + endpoint + "/live", json.dumps([query]).encode(),
                     {"Authorization": authorization, "Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status in (401, 403):
            raise BacklinksError("DataForSEO weigert toegang. Controleer je API-login en API-wachtwoord.")
        if response.status != 200:
            raise BacklinksError(f"DataForSEO antwoordt met HTTP {response.status}.")
        body = response.read(8 * 1024 * 1024 + 1)
        if len(body) > 8 * 1024 * 1024:
            raise BacklinksError("Het DataForSEO-antwoord is te groot.")
        payload = json.loads(body)
        task = (payload.get("tasks") or [{}])[0]
        code = task.get("status_code") or payload.get("status_code")
        if code != 20000:
            raise BacklinksError(f"DataForSEO heeft de aanvraag geweigerd (code {code if type(code) is int else 'onbekend'}). Controleer je API-toegang en saldo.")
        result = task["result"][0]
        if not isinstance(result, dict):
            raise ValueError
        return result
    except (OSError, http.client.HTTPException, UnicodeError, ValueError, AttributeError, KeyError, TypeError, IndexError):
        raise BacklinksError("DataForSEO is tijdelijk onbereikbaar of gaf een ongeldig antwoord.") from None
    finally:
        conn.close()


def backlink_report(credentials, url, limit, status):
    target = urlsplit(url).hostname.removeprefix("www.")
    query = {"target": target, "include_subdomains": True, "backlinks_status_type": status}
    summary = request_data(credentials, "summary", {**query, "rank_scale": "one_hundred"})
    options = {**query, "limit": PAGE_SIZE, "mode": "as_is", "rank_scale": "one_hundred",
               "exclude_internal_backlinks": True}
    rows = {}
    total = None
    loaded = 0
    while loaded < limit:
        page = request_data(credentials, "backlinks", {**options, "offset": loaded})
        if total is None:
            total = page.get("total_count")
        items = page.get("items") or []
        if not isinstance(items, list):
            raise BacklinksError("DataForSEO gaf een ongeldige lijst met backlinks terug.")
        for item in items:
            source, destination = item.get("url_from"), item.get("url_to")
            if not isinstance(source, str) or not isinstance(destination, str):
                continue
            key = (source, destination)
            rows.setdefault(key, {"source": source, "target": destination, "host": item.get("domain_from"),
                         "anchor": item.get("anchor") or "", "rank": item.get("rank"),
                         "dofollow": item.get("dofollow"), "broken": item.get("is_broken"),
                         "lost": item.get("is_lost"), "first_seen": item.get("first_seen"),
                         "last_seen": item.get("last_seen"), "count": item.get("links_count")})
        loaded += len(items)
        if len(items) < PAGE_SIZE or (type(total) is int and loaded >= total):
            break
    return {"source": "DataForSEO", "target": target, "status": status, "limit": limit,
            "date": datetime.now(timezone.utc).isoformat(), "total": total,
            "limited": loaded >= limit and (type(total) is not int or loaded < total),
            "rows": list(rows.values()),
            "metrics": {key: summary.get(key) for key in ("backlinks", "referring_domains", "broken_backlinks", "rank")}}
