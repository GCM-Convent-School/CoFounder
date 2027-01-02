"""What CoFounder remembers. One small SQLite file, readable only by you."""
import json
import os
import re
import sqlite3

from conf import ago, now

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS projects(
  slug TEXT PRIMARY KEY, name TEXT, repo TEXT UNIQUE, branch TEXT, private INTEGER DEFAULT 1, enabled INTEGER DEFAULT 1,
  send_ok INTEGER DEFAULT 0, site TEXT DEFAULT '', about TEXT DEFAULT '', commits INTEGER DEFAULT 0,
  first_seen TEXT, active TEXT DEFAULT '', reviewed TEXT DEFAULT '', withheld TEXT DEFAULT '[]');
CREATE TABLE IF NOT EXISTS ideas(
  id INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT DEFAULT '', created TEXT, division TEXT, kind TEXT, title TEXT, problem TEXT,
  evidence TEXT, proposal TEXT, source TEXT, metric TEXT, expected TEXT,
  impact INTEGER DEFAULT 0, confidence INTEGER DEFAULT 0, effort INTEGER DEFAULT 0, score REAL DEFAULT 0,
  critic TEXT DEFAULT '', sharper TEXT DEFAULT '', status TEXT DEFAULT 'new', reason TEXT DEFAULT '',
  decided TEXT DEFAULT '', branch TEXT DEFAULT '', build_note TEXT DEFAULT '',
  shipped TEXT DEFAULT '', baseline REAL, outcome TEXT DEFAULT '', steps TEXT DEFAULT '[]', build TEXT DEFAULT '', found TEXT DEFAULT '[]', pitch TEXT DEFAULT '', cost TEXT DEFAULT '', later TEXT DEFAULT '', gain TEXT DEFAULT '', plan TEXT DEFAULT '', doubt TEXT DEFAULT '', told TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS snapshots(project TEXT, day TEXT, taken TEXT, metrics TEXT, detail TEXT, PRIMARY KEY(project, day));
CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, engine TEXT DEFAULT 'code', project TEXT DEFAULT '', job TEXT, division TEXT DEFAULT '',
  model TEXT DEFAULT '', ok INTEGER, tokens INTEGER DEFAULT 0, secs INTEGER DEFAULT 0, error TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS reviews(
  id INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT, started TEXT, finished TEXT DEFAULT '', done TEXT DEFAULT '[]',
  status TEXT DEFAULT 'open', note TEXT DEFAULT '', tries INTEGER DEFAULT 0, next_try TEXT DEFAULT '', error TEXT DEFAULT '',
  report INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS reports(
  id INTEGER PRIMARY KEY AUTOINCREMENT, created TEXT, week TEXT UNIQUE, title TEXT, body TEXT, status TEXT DEFAULT 'draft',
  url TEXT DEFAULT '', error TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS remarks(agent TEXT PRIMARY KEY, text TEXT);
CREATE TABLE IF NOT EXISTS talk(
  id INTEGER PRIMARY KEY AUTOINCREMENT, idea INTEGER, at TEXT, who TEXT, text TEXT, offer TEXT DEFAULT '', note TEXT DEFAULT '', used TEXT DEFAULT '', steps TEXT DEFAULT '[]');
CREATE TABLE IF NOT EXISTS jobs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, pid INTEGER, agent TEXT, project TEXT, idea INTEGER DEFAULT 0, division TEXT DEFAULT '',
  model TEXT DEFAULT '', steps TEXT DEFAULT '[]', ended TEXT DEFAULT '', ok INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS todos(id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, project TEXT DEFAULT '', text TEXT, done TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
"""
# new -> proposed | parked | killed; proposed -> approved | rejected | expired;
# approved -> built | build_failed; anything approved -> shipped -> measured
ACCEPTED = ("approved", "built", "build_failed", "shipped", "measured")


def words(s):
    stop = {"a", "an", "the", "for", "to", "of", "and", "in", "on", "with", "by", "so", "add", "show", "make"}
    return {w for w in re.findall(r"[a-z0-9]+", s.lower()) if w not in stop}


def plain_lines(text):
    """The lines of a list, without its bullets and numbers."""
    return [x for x in (re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", x).strip() for x in text.splitlines()) if x]


def similar(a, b):
    x, y = words(a), words(b)
    return bool(x and y) and len(x & y) / len(x | y) >= 0.6


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path, timeout=20)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        have = [t + "." + c["name"] for t in ("ideas", "talk") for c in self.rows("PRAGMA table_info(%s)" % t)]
        for table, name, default in [("talk", "steps", "[]")] + [("ideas",) + x for x in (("found", "[]"), ("pitch", ""), ("cost", ""), ("later", ""), ("gain", ""), ("plan", ""), ("doubt", ""), ("told", ""))]:
            if table + "." + name not in have:
                try:
                    self.write("ALTER TABLE %s ADD COLUMN %s TEXT DEFAULT '%s'" % (table, name, default))
                except sqlite3.OperationalError:
                    pass  # another process added it a moment ago

    def close(self):
        self.db.close()

    def rows(self, q, *a):
        return [dict(r) for r in self.db.execute(q, a)]

    def one(self, q, *a):
        r = self.rows(q, *a)
        return r[0] if r else None

    def write(self, q, *a):
        """Returns the new row's id for an INSERT, otherwise how many rows changed."""
        with self.db:
            c = self.db.execute(q, a)
            return c.lastrowid if q.lstrip().upper().startswith("INSERT") else c.rowcount

    def get(self, k, default=""):
        r = self.one("SELECT v FROM kv WHERE k=?", k)
        return r["v"] if r else default

    def set(self, k, v):
        self.write("INSERT INTO kv VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", k, str(v))

    # --- projects
    def project(self, slug):
        return self.one("SELECT * FROM projects WHERE slug=?", slug)

    def projects(self):
        return self.rows("SELECT * FROM projects ORDER BY commits DESC, slug")

    def set_project(self, slug, **f):
        self.write("UPDATE projects SET %s WHERE slug=?" % ",".join(k + "=?" for k in f), *(list(f.values()) + [slug]))

    # --- jobs
    def log(self, job, ok, project="", engine="code", division="", model="", tokens=0, secs=0, error=""):
        self.write("INSERT INTO runs(at,engine,project,job,division,model,ok,tokens,secs,error) VALUES(?,?,?,?,?,?,?,?,?,?)",
                   now().isoformat(), engine, project, job, division, model, int(ok), tokens, secs, str(error)[:600])

    def usage(self, engine, days=7):
        return self.one("SELECT COUNT(*) n, COALESCE(SUM(tokens),0) t, COALESCE(SUM(ok=0),0) bad FROM runs WHERE engine=? AND at>=?",
                        engine, ago(days=days))

    def remark(self, agent):
        r = self.one("SELECT text FROM remarks WHERE agent=?", agent)
        return r["text"] if r else ""

    # --- measurements
    def add_snapshot(self, project, metrics, detail):
        self.write("INSERT INTO snapshots VALUES(?,?,?,?,?) ON CONFLICT(project,day) DO UPDATE SET "
                   "taken=excluded.taken,metrics=excluded.metrics,detail=excluded.detail",
                   project, now().date().isoformat(), now().isoformat(), json.dumps(metrics), json.dumps(detail))

    def snapshot(self, project, days_ago=0):
        """The newest snapshot at least days_ago days old."""
        r = self.one("SELECT * FROM snapshots WHERE project=? AND day<=? ORDER BY day DESC LIMIT 1", project, ago(days=days_ago)[:10])
        return r and {"day": r["day"], "metrics": json.loads(r["metrics"]), "detail": json.loads(r["detail"])}

    # --- ideas
    def idea(self, i):
        return self.one("SELECT * FROM ideas WHERE id=?", i)

    def ideas(self, *status, project=None):
        q, a = "SELECT * FROM ideas WHERE 1", []
        if status:
            q += " AND status IN (%s)" % ",".join("?" * len(status))
            a += status
        if project:
            q += " AND project=?"
            a.append(project)
        return self.rows(q + " ORDER BY score DESC,id", *a)

    def add_idea(self, project, division, d):
        """Returns the new id, or None when it repeats an earlier idea of this project."""
        if any(similar(d["title"], o["title"]) for o in self.ideas(project=project)):
            return None
        return self.write("INSERT INTO ideas(project,created,division,kind,title,problem,evidence,proposal,source,metric,expected,steps)"
                          " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", project, now().isoformat(), division, d["kind"], d["title"], d["problem"],
                          d["evidence"], d["proposal"], d.get("source", ""), d["metric"], d["expected"],
                          json.dumps([{"text": str(s), "done": False} for s in d.get("steps") or []]))

    # --- what every agent is doing right now
    def working(self):
        out = []
        for j in self.rows("SELECT * FROM jobs WHERE ended='' ORDER BY id"):
            try:
                os.kill(j["pid"], 0)
                out.append(dict(j, steps=json.loads(j["steps"])))
            except OSError:  # its process is gone, so it is not working any more
                self.write("UPDATE jobs SET ended=? WHERE id=?", now().isoformat(), j["id"])
        return out

    # --- the founder's own list
    def todos(self):
        return self.rows("SELECT * FROM todos WHERE done='' ORDER BY id")

    def add_todos(self, text, project=""):
        """One thing per line. Returns how many were added; what is already on the list is not added twice."""
        have, n = {x["text"].lower() for x in self.todos()}, 0
        for x in plain_lines(text)[:20]:
            if x.lower() not in have:
                have.add(x.lower())
                self.write("INSERT INTO todos(at,project,text) VALUES(?,?,?)", now().isoformat(), project, x[:300])
                n += 1
        return n

    # --- the conversation about an idea. who: you, cofounder, or error
    def talk(self, i):
        return self.rows("SELECT * FROM talk WHERE idea=? ORDER BY id", i)

    def say(self, i, who, text, offer="", note="", steps=()):
        return self.write("INSERT INTO talk(idea,at,who,text,offer,note,steps) VALUES(?,?,?,?,?,?,?)", i, now().isoformat(), who, text, offer, note, json.dumps(list(steps)))

    def update(self, i, **f):
        self.write("UPDATE ideas SET %s WHERE id=?" % ",".join(k + "=?" for k in f), *(list(f.values()) + [i]))

    def move(self, i, allowed, **f):
        """Changes an idea only if it is still in one of the allowed states. True when it did."""
        return self.write("UPDATE ideas SET %s WHERE id=? AND status IN (%s)" % (",".join(k + "=?" for k in f), ",".join("?" * len(allowed))),
                          *(list(f.values()) + [i] + list(allowed))) == 1

    def judge(self, verdicts, most):
        """Scores the ideas, keeps the best few and parks the other survivors."""
        lim = lambda n: max(1, min(5, int(n)))
        kept = []
        for i, v in verdicts.items():
            imp, conf, eff = lim(v["impact"]), lim(v["confidence"]), lim(v["effort"])
            score = round(imp * conf / eff, 1)
            self.update(i, impact=imp, confidence=conf, effort=eff, score=score, critic=v["check"], sharper=v.get("sharper", ""),
                        status="parked" if v["verdict"] == "keep" else "killed")
            if v["verdict"] == "keep":
                kept.append((-score, i))
        for _, i in sorted(kept)[:max(0, most)]:
            self.update(i, status="proposed")

    def pick_divisions(self, project, names, n):
        """Longest-neglected first, leaning towards divisions whose ideas are accepted."""
        import datetime
        scored = []
        for pos, d in enumerate(names):
            last = self.one("SELECT MAX(at) t FROM runs WHERE job='scan' AND ok=1 AND project=? AND division=?", project, d)["t"]
            days = 60.0
            if last:
                days = min(60.0, (now() - datetime.datetime.fromisoformat(last)).total_seconds() / 86400)
            r = self.one("SELECT SUM(status IN (%s)) y,SUM(status='rejected') n FROM ideas WHERE project=? AND division=?"
                         % ",".join("'%s'" % s for s in ACCEPTED), project, d)
            yes, no = r["y"] or 0, r["n"] or 0
            scored.append((-days * (0.5 + (yes + 1) / (yes + no + 2)), pos, d))
        return [d for _, _, d in sorted(scored)[:n]]


class Job:
    """One agent at work, for the people watching. The log in `runs` is written separately when it is over."""
    def __init__(self, store, agent, project="", idea=0, division="", model=""):
        self.store, self.steps = store, []
        store.write("DELETE FROM jobs WHERE at<?", ago(days=7))
        self.id = store.write("INSERT INTO jobs(at,pid,agent,project,idea,division,model) VALUES(?,?,?,?,?,?,?)", now().isoformat(), os.getpid(), agent, project, idea, division, model)

    def step(self, text):
        self.steps = (self.steps + [text])[-60:]
        self.store.write("UPDATE jobs SET steps=? WHERE id=?", json.dumps(self.steps, ensure_ascii=False), self.id)

    def end(self, ok):
        self.store.write("UPDATE jobs SET ended=?,ok=? WHERE id=?", now().isoformat(), int(ok), self.id)
