"""Times a public website from this Mac, keeping network time apart from server time."""
import gzip
import http.client
import re
import socket
import statistics
import time
import urllib.error
import urllib.parse
import urllib.request

AGENT = {"User-Agent": "cofounder-check", "Accept-Encoding": "gzip"}


def fetch(url, timeout=20):
    """Returns (status, body, bytes on the wire, ms). One retry, for network blips."""
    try:
        return fetch_once(url, timeout)
    except OSError:
        time.sleep(3)
        return fetch_once(url, timeout)


def fetch_once(url, timeout):
    t = time.time()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=timeout) as r:
            raw, status, enc = r.read(), r.status, r.headers.get("Content-Encoding")
    except urllib.error.HTTPError as e:
        raw, status, enc = e.read(), e.code, e.headers.get("Content-Encoding")
    ms = (time.time() - t) * 1000
    return status, (gzip.decompress(raw) if enc == "gzip" else raw), len(raw), ms


def warm(site, page):
    """Response time and bare round trip on an already open connection, so setup is not mistaken for a slow server."""
    u = urllib.parse.urlsplit(site)
    port = u.port or (443 if u.scheme == "https" else 80)
    c = (http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection)(u.hostname, port, timeout=20)
    trips = []
    for _ in range(3):
        t = time.time()
        socket.create_connection((u.hostname, port), timeout=20).close()
        trips.append((time.time() - t) * 1000)
    times = []
    try:
        for _ in range(4):
            t = time.time()
            c.request("GET", page, headers=AGENT)
            c.getresponse().read()
            times.append((time.time() - t) * 1000)
    finally:
        c.close()
    return round(statistics.median(times[1:])), round(min(trips))


def snapshot(site, endpoint):
    m, d = {}, {}
    home = [fetch(site + "/") for _ in range(3)]
    d["site_status"] = home[0][0]
    m["site_up"] = int(home[0][0] < 400)
    if not m["site_up"]:
        return m, d  # speeds of an error page would only mislead
    m["home_ms"] = round(statistics.median(h[3] for h in home))
    total, m["round_trip_ms"] = warm(site, endpoint or "/")
    m["server_ms"] = max(0, total - m["round_trip_ms"])
    d["timed_page"] = endpoint or "/"
    page = home[0][1].decode("utf-8", "replace")
    parts = re.findall(r"<script[^>]+src=[\"']([^\"']+)", page) + re.findall(r"<link[^>]+rel=[\"']stylesheet[\"'][^>]*href=[\"']([^\"']+)", page)
    host = urllib.parse.urlsplit(site).netloc
    urls = [u for u in (urllib.parse.urljoin(site + "/", p) for p in parts) if urllib.parse.urlsplit(u).netloc == host][:12]
    m["first_load_kb"] = round((home[0][2] + sum(fetch(u)[2] for u in urls)) / 1024, 1)
    gaps = [p for p in ("/robots.txt", "/sitemap.xml") if fetch(site + p)[0] != 200]
    gaps += [t for t in ('rel="manifest"', "og:title", "og:image") if t not in page]
    m["share_seo_gaps"], d["share_seo_gaps"] = len(gaps), gaps
    return m, d
