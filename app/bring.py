"""Brings in the memory of the single-project UpNotes engine. Reads the old folder, never changes it."""
import json
import os
import re
import shutil
import sqlite3

import github
from conf import now, path, read, save

OLD = os.environ.get("UPNOTES_ENGINE_HOME") or os.path.expanduser("~/.upnotes-engine")
SITE = "https://upnotes.gcmconventschool.in"


def upnotes(store):
    if store.get("imported:upnotes"):
        return "Already imported on " + store.get("imported:upnotes")
    old = sqlite3.connect("file:%s?mode=ro" % os.path.join(OLD, "state.db"), uri=True)
    old.row_factory = sqlite3.Row
    rows = lambda t: [dict(r) for r in old.execute("SELECT * FROM " + t)]
    ideas, snaps, runs, kv = rows("ideas"), rows("snapshots"), rows("runs"), {r["k"]: r["v"] for r in rows("kv")}
    if store.ideas():
        raise SystemExit("Import first, before any new review: idea numbers would clash.")
    seen = min([i["created"] for i in ideas] + [now().isoformat()])
    if not store.project("upnotes"):
        store.write("INSERT INTO projects(slug,name,repo,branch,private,send_ok,first_seen) VALUES('upnotes','UpNotes','GCM-Convent-School/UPNOTES','main',0,1,?)", seen)
    store.set_project("upnotes", name="UpNotes", site=SITE, reviewed=kv.get("tick_at", ""),
                      about="The study-material portal of GCM Convent School, a CBSE school in Dirba, Punjab, India.")
    p = store.project("upnotes")
    for i in ideas:
        store.write("INSERT INTO ideas(project,%s) VALUES('upnotes',%s)" % (",".join(i), ",".join("?" * len(i))), *i.values())
    for s in snaps:
        m, d = json.loads(s["metrics"]), json.loads(s["detail"])
        if "tests_ok" in m:
            m["checks_failing"] = 0 if m.pop("tests_ok") else 1
        if "library_api_ms" in m and "round_trip_ms" in m:
            m["server_ms"] = max(0, m.pop("library_api_ms") - m["round_trip_ms"])
        store.write("INSERT INTO snapshots VALUES('upnotes',?,?,?,?)", s["day"], s["taken"], json.dumps(m), json.dumps(d))
    for r in runs:
        store.write("INSERT INTO runs(at,engine,project,job,division,model,ok,tokens,secs,error) VALUES(?,?,'upnotes',?,?,?,?,?,?,?)", r["at"], "agy" if r["model"] else "code",
                    r["job"], r["division"], r["model"], r["ok"], r["tokens"], r["secs"], r["error"])
    if kv.get("tick_at"):
        store.write("INSERT INTO reviews(project,started,finished,done,status,note,report) VALUES('upnotes',?,?,?,'done',?,0)", seen, kv["tick_at"],
                    json.dumps(["update", "measure", "learn", "understand", "scan", "challenge"]), kv.get("note", ""))
    for f in ("brain.md", "founder.md", "lessons.md"):
        if read(os.path.join(OLD, f)):
            save(github.folder(p, f), read(os.path.join(OLD, f)))
    if kv.get("brain_head"):
        store.set("brain:upnotes", kv["brain_head"])
    if os.path.isdir(os.path.join(OLD, "briefs")):
        shutil.copytree(os.path.join(OLD, "briefs"), github.folder(p, "history", "briefs"), dirs_exist_ok=True)
    github.update(p)
    # A branch the old engine already built comes along under its own name.
    repo = github.folder(p, "repo")
    for b in re.findall(r"engine/idea-\d+", github.git("for-each-ref", "--format=%(refname:short)", "refs/heads/engine", cwd=os.path.join(OLD, "repo"))):
        github.git("fetch", "-q", os.path.join(OLD, "repo"), "+%s:%s" % (b, b), cwd=repo)
    store.set("imported:upnotes", now().isoformat())
    return "Imported %d ideas, %d days of measurements and %d jobs." % (len(ideas), len(snaps), len(runs))
