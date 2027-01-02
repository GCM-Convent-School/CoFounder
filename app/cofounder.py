#!/usr/bin/env python3
"""CoFounder reviews your projects while the Mac is idle and brings you a few improvements a week.

  cofounder                 open the dashboard
  cofounder status          what it is doing, or why it waits
  cofounder pause | resume  stop or restart background work
  cofounder review NAME     review one project now, without waiting for the Mac to be idle
  cofounder build N         build accepted idea N now, or right after the work under way
  cofounder explain         put open ideas and finished builds that lack it into plain words (again: all of them)
  cofounder report          write this week's report now; it is not posted
  cofounder updesk-login    connect UpDesk for the weekly report
  cofounder import-upnotes  bring in the old UpNotes engine's memory (once)
"""
import fcntl
import os
import subprocess
import sys

os.umask(0o077)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import engine
from conf import now, path, setting
from store import Store


def locked(fn, quiet=False, wait=False):
    """One job at a time. wait: stand in line behind the work under way. While it works, the Mac does not fall asleep under it."""
    with open(path("lock"), "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except OSError:
            return None if quiet else sys.exit("CoFounder is already working. Try again when it has finished.")
        s = Store(path("state.db"))
        s.set("stop", "")
        s.close()
        awake = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())], stdin=subprocess.DEVNULL)
        try:
            fn()
        finally:
            awake.kill()
            awake.wait()


def now_please(e, fn):
    try:
        fn()
    except engine.Pause as why:
        print("Stopped:", why)
    finally:
        e.store.set("doing", "")


def main(argv):
    cmd, args = (argv[0] if argv else "open"), argv[1:]
    if cmd in ("-h", "--help", "help"):
        return print(__doc__)
    os.makedirs(path("logs"), exist_ok=True)
    if cmd == "serve":
        import web
        return web.serve()
    if cmd == "open":
        import web
        return subprocess.run(["/usr/bin/open", web.ticket()])
    store = Store(path("state.db"))
    if cmd == "wake":  # launchd calls this every two minutes
        if engine.should_open(store):
            store.set("opened", now().date().isoformat())
            store.set("news", "")
            import web
            subprocess.run(["/usr/bin/open", web.ticket()])
        if not store.get("paused"):
            engine.resume(store)
        if engine.rushed(store):  # pressed in the dashboard, and the Mac restarted before it was done
            e = engine.Engine(store, forced=True)
            return locked(lambda: now_please(e, e.build_rushed), quiet=True)
        if engine.why_wait(store):
            return None
        locked(engine.Engine(store).wake, quiet=True)
    elif cmd == "status":
        nxt = engine.due(store)
        print(store.get("doing") or engine.why_wait(store) or "Ready")
        print(engine.on_hold(store) or "Next: " + (", ".join(nxt) or "nothing is due"))
        for k in ("agy", "claude"):
            if store.get("blocked:" + k):
                print("Needs you: " + store.get("blocked:" + k))
    elif cmd in ("pause", "resume"):
        store.set("paused", "1" if cmd == "pause" else "")
        print("Paused." if cmd == "pause" else "Running again.")
    elif cmd == "review" and args:
        p = store.project(args[0].lower())
        if not p:
            sys.exit("Which project? " + ", ".join(x["slug"] for x in store.projects()))
        if not p["send_ok"]:
            sys.exit("%s is private. Allow its code to go to Antigravity in the dashboard first." % p["name"])
        e = engine.Engine(store, forced=True)
        r = store.one("SELECT * FROM reviews WHERE project=? AND status='open'", p["slug"])
        locked(lambda: now_please(e, lambda: e.review(r or e.start_review(p["slug"]))))
    elif cmd == "build" and args and args[0].lstrip("#").isdigit():
        i = store.idea(int(args[0].lstrip("#")))
        if not i or i["status"] != "approved" or i["kind"] != "code":
            sys.exit("Only an accepted code idea can be built.")
        if not store.project(i["project"])["send_ok"]:
            sys.exit("This project is private. Allow its code to go to Antigravity in the dashboard first.")
        engine.rush(store, i["id"])
        e = engine.Engine(store, forced=True)
        locked(lambda: now_please(e, e.build_rushed), wait=True)
    elif cmd == "rush":  # the dashboard calls this after Complete now
        e = engine.Engine(store, forced=True)
        locked(lambda: now_please(e, e.build_rushed), wait=True)
    elif cmd == "explain":
        e = engine.Engine(store, forced=True)
        locked(lambda: now_please(e, lambda: e.explain_all("again" in args)))
    elif cmd == "report":
        def write():
            week = engine.Engine(store, forced=True).report_week()
            made = engine.write_report(store, week, again=True)
            r = store.one("SELECT * FROM reports WHERE week=?", week)
            print("%s\n\n%s" % (r["title"], r["body"]) if r else "Nothing was reviewed since the last report.")
            if r and not made:
                print("\nThis one was already posted, so it was not changed.")
        locked(write)
    elif cmd == "updesk-login":
        import updesk
        try:
            updesk.login(lambda url: subprocess.run(["/usr/bin/open", url]))
            names = updesk.call("list_projects", {})["projects"]
        except updesk.UpdeskError as x:
            sys.exit(str(x))
        store.set("updesk_connected", "1")
        print("Connected. Your UpDesk projects: %s\nThe weekly report goes to: %s" % (", ".join(names), setting(store, "updesk_project") or "none chosen yet, see Settings"))
    elif cmd == "import-upnotes":
        import bring
        print(bring.upnotes(store))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
