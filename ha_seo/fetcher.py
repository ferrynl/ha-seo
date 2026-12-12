"""Bounded public HTTP requests with DNS validation and address pinning."""
import http.client
import ipaddress
import re
import socket
from dataclasses import dataclass
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

MAX_BODY = 2 * 1024 * 1024
HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z")


class FetchError(ValueError):
    pass


def normalize_url(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 2048:
        raise FetchError("Vul een geldige openbare website-URL in.")
    value = value.strip()
    if any(ord(char) <= 32 or ord(char) == 127 for char in value) or "\\" in value:
        raise FetchError("De URL bevat ongeldige tekens.")
    if "://" not in value:
        value = "https://" + value
    try:
        parts = urlsplit(value)
        host = (parts.hostname or "").rstrip(".").encode("idna").decode("ascii").lower()
        port = parts.port
    except (ValueError, UnicodeError) as error:
        raise FetchError("De URL of domeinnaam is ongeldig.") from error
    if (parts.scheme not in {"http", "https"} or not host or "@" in parts.netloc
            or port not in {None, 443 if parts.scheme == "https" else 80}):
        raise FetchError("Gebruik HTTP of HTTPS zonder inloggegevens of afwijkende poort.")
    if len(host) > 253 or "." not in host or not all(HOST_LABEL.fullmatch(x) for x in host.split(".")):
        raise FetchError("Gebruik een openbare domeinnaam.")
    if host.endswith((".localhost", ".local", ".internal", ".lan", ".home.arpa")):
        raise FetchError("Gebruik een openbare domeinnaam.")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise FetchError("Gebruik een domeinnaam in plaats van een IP-adres.")
    path = quote(parts.path or "/", safe="/%:@!$&'()*+,;=-._~")
    query = quote(parts.query, safe="/%?:@!$&'()*+,;=-._~")
    return urlunsplit((parts.scheme, host, path, query, ""))


def public_address(value):
    address = ipaddress.ip_address(value)
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None or any(
            address in network for network in (
                ipaddress.ip_network("64:ff9b::/96"),
                ipaddress.ip_network("64:ff9b:1::/48"),
                ipaddress.ip_network("2002::/16"),
                ipaddress.ip_network("2001::/32"),
            )
        ):
            return False
    return address.is_global and not address.is_multicast and not address.is_reserved


@dataclass
class Response:
    url: str
    status: int
    headers: dict
    body: bytes
    redirects: int


def connect_request(url):
    parts = urlsplit(url)
    port = 443 if parts.scheme == "https" else 80
    records = socket.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)
    if not records or any(not public_address(record[4][0]) for record in records):
        raise FetchError("Het domein verwijst naar een afgeschermd netwerkadres.")

    # Use the validated addresses directly while preserving HTTP Host and TLS SNI.
    def dial(_destination, timeout, _source_address):
        last_error = OSError("Geen bereikbaar netwerkadres.")
        for family, kind, protocol, _, address in records:
            sock = socket.socket(family, kind, protocol)
            try:
                sock.settimeout(timeout)
                sock.connect(address)
                return sock
            except OSError as error:
                sock.close()
                last_error = error
        raise last_error

    connection_type = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    connection = connection_type(parts.hostname, port, timeout=5)
    connection._create_connection = dial
    target = parts.path + ("?" + parts.query if parts.query else "")
    return connection, target


def fetch(url, accept, limit=MAX_BODY, *, guard=None):
    for redirects in range(5):
        url = normalize_url(url)
        if guard is not None:
            guard(url)
        connection, target = connect_request(url)
        try:
            connection.request("GET", target, headers={
                "User-Agent": "HA-SEO/0.2 (+https://github.com/ferrynl/ha-seo)",
                "Accept": accept,
                "Accept-Encoding": "identity",
                "Connection": "close",
            })
            with connection.getresponse() as response:
                if response.status in {301, 302, 303, 307, 308}:
                    location = response.getheader("Location")
                    if not location:
                        raise FetchError("De redirect heeft geen bestemmings-URL.")
                    url = urljoin(url, location)
                    continue
                headers = {
                    name: response.getheader(name, "") for name in
                    ("Content-Type", "Content-Encoding", "X-Robots-Tag")
                }
                if not 200 <= response.status < 300:
                    return Response(url, response.status, headers, b"", redirects)
                if headers["Content-Encoding"].lower() not in {"", "identity"}:
                    raise FetchError("De server stuurde een niet-ondersteunde antwoordcompressie.")
                body = response.read(limit + 1)
                if len(body) > limit:
                    raise FetchError("De respons is te groot voor deze audit.")
                return Response(url, response.status, headers, body, redirects)
        finally:
            connection.close()
    raise FetchError("De pagina verwijst te vaak door.")
