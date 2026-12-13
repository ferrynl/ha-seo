"""Read-only Google Search Console client using OAuth user credentials."""

import http.client
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlencode, urlsplit

SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
PERIODS = (7, 28, 90)
ROW_LIMIT = 500
KEYWORD_PAGE_SIZE = 5000
KEYWORD_LIMIT = 25000
API_HOST = "www.googleapis.com"
API_PATH = "/webmasters/v3/sites"


class SearchConsoleError(Exception):
    pass


def oauth_client(data):
    client_id, secret = data.get("client_id"), data.get("client_secret")
    if not isinstance(client_id, str) or not re.fullmatch(r"[a-zA-Z0-9._-]{1,200}\.apps\.googleusercontent\.com", client_id):
        raise ValueError("Vul het client-ID van je Google OAuth-webapp in.")
    if not isinstance(secret, str) or not re.fullmatch(r"[A-Za-z0-9_.~-]{1,512}", secret):
        raise ValueError("Vul het clientgeheim van je Google OAuth-webapp in.")
    return {"client_id": client_id, "client_secret": secret}


def exchange_code(client, code, origin):
    payload = request_google("oauth2.googleapis.com", "/token", data={
        **client, "grant_type": "authorization_code", "code": code, "redirect_uri": origin,
    })
    scope = payload.get("scope")
    if not isinstance(scope, str) or SCOPE not in scope.split():
        raise SearchConsoleError("Geef Google leestoegang voor Search Console en probeer opnieuw.")
    refresh_token = payload.get("refresh_token")
    if not isinstance(refresh_token, str) or not 1 <= len(refresh_token) <= 2048:
        raise SearchConsoleError("Google gaf geen permanent toegangstoken. Trek de app-toegang in je Google-account in en koppel opnieuw.")
    return {**client, "refresh_token": refresh_token}


def request_google(host, path, *, token=None, data=None, json_body=None):
    connection = http.client.HTTPSConnection(host, timeout=7)
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if json_body is not None:
        data = json.dumps(json_body).encode()
        headers["Content-Type"] = "application/json"
    elif data is not None:
        data = urlencode(data).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    try:
        connection.request("POST" if data is not None else "GET", path, data, headers)
        response = connection.getresponse()
        if response.status in (400, 401) and host == "oauth2.googleapis.com":
            raise SearchConsoleError("Google accepteert de OAuth-aanvraag niet. Controleer het client-ID, het clientgeheim en de ingestelde oorsprong of koppel opnieuw via Instellingen.")
        if response.status == 403:
            raise SearchConsoleError("Google weigert toegang. Controleer of de Search Console API aanstaat en je account toegang heeft tot de property.")
        if response.status == 429:
            raise SearchConsoleError("Google heeft de aanvraaglimiet bereikt. Probeer het later opnieuw.")
        if response.status != 200:
            raise SearchConsoleError("Google Search Console antwoordt met HTTP " + str(response.status) + ".")
        body = response.read(4 * 1024 * 1024 + 1)
        if len(body) > 4 * 1024 * 1024:
            raise SearchConsoleError("Het antwoord van Google is te groot.")
        payload = json.loads(body)
        if not isinstance(payload, dict):
            raise SearchConsoleError("Google gaf een ongeldig antwoord terug.")
        return payload
    except (OSError, http.client.HTTPException, UnicodeError, ValueError):
        raise SearchConsoleError("Google is tijdelijk niet bereikbaar of gaf een ongeldig antwoord terug.") from None
    finally:
        connection.close()


def access_token(credentials):
    payload = request_google("oauth2.googleapis.com", "/token", data={
        **credentials, "grant_type": "refresh_token", "scope": SCOPE,
    })
    token = payload.get("access_token")
    if not isinstance(token, str) or not re.fullmatch(r"[a-zA-Z0-9._~+/-]+=*", token):
        raise SearchConsoleError("Google gaf geen geldig OAuth-token terug.")
    scopes = payload.get("scope")
    if isinstance(scopes, str) and SCOPE not in scopes.split():
        raise SearchConsoleError("Autoriseer opnieuw met leestoegang voor Search Console.")
    return token


def covers_site(property_url, site_url):
    site = urlsplit(site_url)
    if property_url.startswith("sc-domain:"):
        domain = property_url.removeprefix("sc-domain:").lower()
        return site.hostname == domain or site.hostname.endswith("." + domain)
    prop = urlsplit(property_url)
    return (prop.scheme, prop.netloc) == (site.scheme, site.netloc) and site.path.startswith(prop.path)


def properties(token, site_url):
    entries = request_google(API_HOST, API_PATH, token=token).get("siteEntry", [])
    return sorted({
        entry["siteUrl"] for entry in entries
        if entry.get("permissionLevel") in {"siteOwner", "siteFullUser", "siteRestrictedUser"}
        and isinstance(entry.get("siteUrl"), str) and covers_site(entry["siteUrl"], site_url)
    })


def performance(token, property_url, days):
    # Google's report dates use Pacific Time. An 80-hour buffer leaves three
    # calendar days for finalization, including the UTC-to-Pacific offset.
    now = datetime.now(timezone.utc)
    end = (now - timedelta(hours=80)).date()
    start = end - timedelta(days=days - 1)
    path = API_PATH + "/" + quote(property_url, safe="") + "/searchAnalytics/query"
    body = {"startDate": start.isoformat(), "endDate": end.isoformat(), "type": "web", "dataState": "final"}

    def fetch(dimension):
        limit = KEYWORD_PAGE_SIZE if dimension == "query" else ROW_LIMIT if dimension else 1
        maximum = KEYWORD_LIMIT if dimension == "query" else limit
        items = {}
        for offset in range(0, maximum, limit):
            query = {**body, "dimensions": [dimension] if dimension else [],
                     "rowLimit": limit, "startRow": offset}
            rows = request_google(API_HOST, path, token=token, json_body=query).get("rows", [])
            for row in rows:
                item = {key: row.get(key) for key in ("clicks", "impressions", "ctr", "position")}
                label = row["keys"][0] if dimension else ""
                if dimension:
                    item["label"] = label
                items.setdefault(label, item)
            if len(rows) < limit:
                return list(items.values()), False
        return list(items.values()), True

    # Totals come from a separate request because query-level rows omit anonymized searches.
    with ThreadPoolExecutor(max_workers=4) as executor:
        totals, queries, pages, daily = executor.map(fetch, (None, "query", "page", "date"))
    return {"property": property_url, "days": days, "start": body["startDate"], "end": body["endDate"],
            "synced_at": now.isoformat(), "totals": totals[0][0] if totals[0] else None, "queries": queries[0],
            "queries_limited": queries[1], "keyword_limit": KEYWORD_LIMIT,
            "pages": pages[0], "daily": daily[0], "row_limit": ROW_LIMIT}
