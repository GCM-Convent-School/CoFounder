"""Measures a project with plain code. No AI, no login."""
import json
import os
import re

import checks
import github
import safe
import upnotes
import web_probe
from conf import read, save

# The only numbers an idea may promise to move. name: (direction that is good, meaning)
METRICS = {
    "checks_failing": ("down", "the project's own checks that fail on its main branch"),
    "test_lines_pct": ("up", "lines of tests per 100 lines of code"),
    "largest_file_lines": ("down", "lines in the longest hand-written source file"),
    "todo_count": ("down", "TODO and FIXME notes left in the code"),
    "open_issues": ("down", "open issues and pull requests on GitHub"),
    "site_up": ("up", "1 when the public site answers"),
    "home_ms": ("down", "home page on a new visit, ms: mostly network and secure-connection setup, not server work"),
    "round_trip_ms": ("down", "one bare network round trip from this Mac, ms. No code change can move it"),
    "server_ms": ("down", "server work for the timed page, ms: response time on an open connection minus one round trip"),
    "first_load_kb": ("down", "home page plus its own scripts and styles, KB compressed"),
    "share_seo_gaps": ("down", "missing basics: robots, sitemap, app manifest, share preview tags"),
}
BY_HAND = "by_hand"
METRICS_NOTE = {BY_HAND: "no number exists for this; the founder will look by hand after 14 days, so `expected` must say exactly what to look at and what counts as better"}
FACTS = {"commits_28d": "commits on the main branch in the last 28 days", "code_lines": "lines of hand-written code"}
CODE = (".go", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".svelte", ".vue", ".py", ".css", ".scss", ".sql", ".sh", ".php", ".rb", ".swift")
TEST = re.compile(r"(_test\.\w+|\.(test|spec)\.\w+)$|(^|/)(tests?|__tests__)/|(^|/)test_[^/]*\.py$")
GENERATED = re.compile(r"\.min\.|(^|/)(vendor|dist|build|generated|graphify-out)/|-lock\.|\.d\.ts$")


def metrics_for(p):
    return dict(METRICS, **upnotes.METRICS) if p["slug"] == "upnotes" else METRICS


def meaning(p, k):
    return metrics_for(p).get(k, ("", METRICS_NOTE.get(k) or FACTS.get(k, k)))[1]


def allowed(p, snap):
    """Only numbers that were really measured can be promised, plus the by-hand check."""
    return [k for k in metrics_for(p) if snap and k in snap["metrics"] and k != "round_trip_ms"] + [BY_HAND]


def code_facts(tree):
    code = tests = todo = 0
    longest = (0, "")
    biggest = []
    for f in github.tracked(tree):
        if not f.endswith(CODE) or GENERATED.search(f):
            continue
        lines = read(os.path.join(tree, f)).splitlines()
        n = sum(bool(l.strip()) for l in lines)
        todo += sum(bool(re.search(r"\b(TODO|FIXME)\b", l)) for l in lines)
        if TEST.search(f):
            tests += n
        else:
            code += n
            biggest.append((len(lines), f))
    biggest.sort(reverse=True)
    longest = biggest[0][0] if biggest else 0
    return {"code_lines": code, "test_lines_pct": round(100 * tests / max(1, code), 1), "largest_file_lines": longest, "todo_count": todo}, \
           {"longest_files": [{"file": f, "lines": n} for n, f in biggest[:6]]}


def main_checks(p):
    """Results of the project's checks on its main branch, remembered per commit."""
    repo, head = github.folder(p, "repo"), github.git("rev-parse", "HEAD", cwd=github.folder(p, "repo"))
    memo = github.folder(p, "checks.json")
    old = json.loads(read(memo, "{}"))
    if old.get("head") != head:
        old = {"head": head, "result": checks.run(repo, github.folder(p))}
        save(memo, json.dumps(old))
    return old["result"]


def snapshot(p, store):
    """Every sensor stands alone: one failing is recorded and the rest still count."""
    week = store.snapshot(p["slug"], 7)
    repo = github.folder(p, "repo")

    def code():
        m, d = code_facts(repo)
        result = main_checks(p)
        m["checks_failing"] = sum(bool(v) and not checks.cannot_run(v) for v in result.values())
        d["checks"] = {k: "passes" if not v else ("unknown, cannot run in CoFounder's offline sandbox: " if checks.cannot_run(v) else "fails: ") + safe.scrub(v[-400:])
                       for k, v in result.items()}
        if not result:
            del m["checks_failing"]
            d["checks"] = "This project has no checks CoFounder can run."
        return m, d

    def history():
        log = github.git("log", "--since=28 days ago", "--format=%h %ad %s", "--date=short", cwd=repo).splitlines()
        return {"commits_28d": len(log)}, {"head": github.git("rev-parse", "HEAD", cwd=repo), "recent_commits": log[:30]}

    def issues():
        return {"open_issues": int(github.gh("api", "repos/" + p["repo"], "--jq", ".open_issues_count"))}, {}

    sensors = [("code", code), ("history", history), ("GitHub", issues)]
    if p["site"]:
        if p["slug"] == "upnotes":
            sensors.append(("library", lambda: upnotes.snapshot(p["site"], week)))
        sensors.append(("site", lambda: web_probe.snapshot(p["site"], "/api/explore?limit=24" if p["slug"] == "upnotes" else "")))
    metrics, detail, errors = {}, {}, []
    for name, get in sensors:
        try:
            m, d = get()
            metrics.update(m)
            detail.update(d)
        except Exception as e:
            errors.append("%s: %s" % (name, str(e)[:300]))
    if not p["site"]:
        detail["site"] = "Unknown: no public address is set for this project, so nothing about its speed or use was measured."
    if not week:
        detail["history"] = "Unknown: measured for less than a week. This does NOT mean nothing changed."
    detail["sensor_errors"] = errors
    return metrics, detail


def outcome(p, i, after, days):
    if i["metric"] == BY_HAND:
        return "check by hand after %d days: %s" % (days, i["expected"])
    k, before = i["metric"], i["baseline"]
    if after is None:
        return "unknown: %s could not be measured" % meaning(p, k)
    if before is None:
        return "%s is %g after %d days; there was no earlier value to compare with" % (meaning(p, k), after, days)
    up = metrics_for(p).get(k, ("up", ""))[0] == "up"
    word = "unchanged" if after == before else "better" if (after > before) == up else "worse"
    return "%s: %s went from %g to %g in %d days" % (word, meaning(p, k), before, after, days)
