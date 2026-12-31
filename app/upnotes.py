"""UpNotes only: reads its public library the way a student would. No login, no personal data."""
import collections
import concurrent.futures as cf
import json
import time
import urllib.parse

from web_probe import fetch

# Extra numbers for UpNotes. name: (direction that is good, meaning)
METRICS = {
    "views_total": ("up", "file views since launch"),
    "views_7d": ("up", "file views in the last 7 days"),
    "downloads_total": ("up", "downloads since launch"),
    "pct_never_opened": ("down", "% of files no one has opened"),
    "views_per_file": ("up", "average views per file"),
    "chapter_files": ("up", "files that are not past papers"),
    "classes_covered": ("up", "classes with at least one file"),
    "search_misses": ("down", "test searches that find nothing"),
    "sync_age_min": ("down", "minutes since the last Drive sync finished"),
}


def get_json(url):
    status, body, _, _ = fetch(url)
    if status != 200:
        raise RuntimeError("%s returned %s" % (url, status))
    return json.loads(body)


def library(site):
    first = get_json(site + "/api/explore?limit=60")
    pages = ["%s/api/explore?limit=60&offset=%d" % (site, off) for off in range(60, min(first["total"], 6000), 60)]
    files = list(first["items"])
    with cf.ThreadPoolExecutor(3) as ex:
        for page in ex.map(get_json, pages):
            files += page["items"]
    return list({f["id"]: f for f in files}.values())


def summarise(files):
    """Turns the file list into metrics and a breakdown agents can reason about."""
    views = sum(f["views"] for f in files)
    n = max(1, len(files))
    metrics = {
        "files": len(files), "views_total": views, "downloads_total": sum(f["downloads"] for f in files),
        "pct_never_opened": round(100 * sum(f["views"] + f["downloads"] == 0 for f in files) / n, 1),
        "views_per_file": round(views / n, 2),
        "chapter_files": sum(f["material"] != "papers" for f in files),
        "classes_covered": len({f["class"] for f in files if f["class"]}),
    }
    by_type = collections.defaultdict(lambda: {"files": 0, "views": 0, "downloads": 0, "ever_opened": 0})
    shelf = collections.defaultdict(collections.Counter)
    for f in files:
        t = by_type[f["material"]]
        t["files"] += 1
        t["views"] += f["views"]
        t["downloads"] += f["downloads"]
        t["ever_opened"] += f["views"] + f["downloads"] > 0
        shelf["%s / %s" % (f["class"] or "?", f["subject"] or "?")][f["material"]] += 1
    top = sorted(files, key=lambda f: -(f["views"] + 2 * f["downloads"]))[:12]
    detail = {
        "by_type": dict(by_type),
        "files_by_class_subject_type": {k: dict(v) for k, v in sorted(shelf.items())},
        "most_opened": [{"name": f["name"], "views": f["views"], "downloads": f["downloads"], "type": f["material"]} for f in top],
        "no_class_or_subject": sum(not f["class"] or not f["subject"] for f in files),
        "missing_year_on_papers": sum(f["material"] == "papers" and not f["year"] for f in files),
    }
    return metrics, detail


def moved(files, before):
    """Files whose views grew since an earlier snapshot. The portal itself only keeps running totals."""
    if not before:
        return "Unknown: the engine has measured for less than a week. This does NOT mean there was no activity."
    old = before["detail"].get("views_by_id", {})
    up = [(f["views"] - old.get(f["id"], 0), f["name"]) for f in files if f["views"] > old.get(f["id"], 0)]
    return [{"name": n, "new_views": d} for d, n in sorted(up, reverse=True)[:12]]


PROBES = ["real numbers", "maths ch 1", "math", "trigonometry", "trignometry", "chemistry class 12 2025", "physics notes", "sst", "science worksheet",
          "sample paper 2026", "hindi", "class 9"]


def snapshot(site, week):
    files = library(site)
    m, d = summarise(files)
    if week:
        m["views_7d"] = m["views_total"] - week["metrics"].get("views_total", 0)
    d["opened_since_last_week"] = moved(files, week)
    d["views_by_id"] = {f["id"]: f["views"] for f in files if f["views"]}
    found = {}  # /api/explore is the search the student site uses; /api/search is not called by it
    with cf.ThreadPoolExecutor(3) as ex:
        for q, r in zip(PROBES, ex.map(lambda q: get_json(site + "/api/explore?" + urllib.parse.urlencode({"q": q, "limit": 1})), PROBES)):
            found[q] = r["total"]
    m["search_misses"], d["search_results"] = sum(v == 0 for v in found.values()), found
    st = get_json(site + "/api/status")
    done = (st.get("last_sync") or {}).get("finished")
    if done:
        t = time.mktime(time.strptime(done[:19], "%Y-%m-%dT%H:%M:%S")) - time.timezone
        m["sync_age_min"] = max(0, round((time.time() - t) / 60))
    return m, d
