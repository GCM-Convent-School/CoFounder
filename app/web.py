"""The dashboard. Plain pages and forms with no scripts, served to this Mac only."""
import datetime
import hmac
import html as H
import http.server
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
import urllib.parse

import agy
import engine
import github
import harbour
import live
import sense
from conf import AGY_MODELS, APP, BUILDERS, CLAUDE_MODELS, DAYS, PORT, SETTINGS, check_setting, is_claude, now, path, plain_steps, read, save, setting
from store import Store, plain_lines

e = lambda s: H.escape(str(s))  # everything shown may have come from a model or the web
HOSTS = {"127.0.0.1:%d" % PORT, "localhost:%d" % PORT}
STATUS = {"new": "Not judged yet", "parked": "Good, but not among the best", "killed": "Killed by the critic", "proposed": "Waiting for you",
          "approved": "Accepted", "rejected": "Rejected", "expired": "Expired", "built": "Built, ready to review", "build_failed": "Build failed",
          "shipped": "Shipped, being measured", "measured": "Measured"}

NAV = (("/", "Home"), ("/mine", "My list"), ("/decide", "Decide"), ("/builds", "Builds"), ("/projects", "Projects"), ("/agents", "Team"), ("/more", "More"))
TEAM = {"desk": "Chief of staff", "talk": "Partner", "scan": "Scout", "critic": "Skeptic", "explain": "Explainer", "brain": "Analyst", "retro": "Coach", "shared": "Librarian", "build": "Builder", "review": "Reviewer"}
HUE = {a: n for n, a in enumerate(TEAM)}
MORE = (("/ideas", "All ideas", "Every idea so far and what became of it"), ("/report", "Weekly report", "What was found this week, and posting it to UpDesk"),         ("/log", "Log", "Every job, failure and token used"), ("/settings", "Settings", "Timing, limits, models, and pausing the background work"))
# One tap is enough to say no. Each of these teaches the agents something different.
REASONS = ("Not important enough now", "Too big for what it gives", "We already have this", "I don't believe the evidence", "Not how we want to do it")


ASKS = ("Explain it more simply", "What could go wrong?", "Should we do this now?")
BUILT_ASKS = ("Explain it more simply", "What should I fix first?", "Is it safe to put live?")
LEVELS = {"fix": "Fix this first", "rare": "Rare", "small": "Small"}
DESK_ASKS = ("What should I do first today?", "What is the quickest win?", "Which project needs me most?")


def other(who):
    return BUILDERS[1 - BUILDERS.index(who)]


done_before = engine.done_before


def short(text):
    """A reviewer's finding without the technical cause, which it puts in brackets at the end."""
    return re.sub(r"\s*\([^()]*(\([^()]*\)[^()]*)*\)\.?\s*$", "", text) or text


_reading = threading.Lock()


def refresh(store):
    """Reads both engines' limits again in the background when the last reading is old. The page fills in by itself."""
    if min(store.get("quota_at"), store.get("quota_at:claude")) > engine.ago(minutes=5) or not _reading.acquire(blocking=False):
        return

    def read_both():
        try:
            st = Store(path("state.db"))
            try:
                engine.read_claude(st)
                found = agy.models()
                if found:
                    st.set("models:agy", json.dumps(found))
                engine.Engine(st, forced=True).need_agy()
            except (engine.Pause, agy.AgyError, OSError):
                pass  # recorded; the page shows the reading, or that there is none
            finally:
                st.close()
        finally:
            _reading.release()
    threading.Thread(target=read_both, daemon=True).start()


def model_key(store, agent):
    """The setting that holds this agent's model."""
    if agent == "build":
        return "model_build" if engine.builder(store) == "Claude" else "model_build_agy"
    return "model_" + {"shared": "retro"}.get(agent, agent)


class Problem(Exception):
    """Shown to the person as a sentence."""


class NotFound(Exception):
    pass


def day(s):
    if not s:
        return "never"
    d = datetime.datetime.fromisoformat(s[:19].replace("Z", ""))
    return "%d %s%s" % (d.day, d.strftime("%b"), "" if d.year == now().year else d.strftime(" %Y"))


def number(v):
    return format(v, ",") if isinstance(v, int) else "%g" % v


def token():
    p = path("dashboard.key")
    if not read(p):
        save(p, secrets.token_urlsafe(32))
        os.chmod(p, 0o600)
    return read(p)


def ticket():
    """A one-time address that signs a browser in. Only something that can write to ~/.cofounder can make one."""
    t = secrets.token_urlsafe(32)
    save(path("ticket"), t)
    return "http://127.0.0.1:%d/enter?t=%s" % (PORT, t)


def same(a, b):
    return bool(a and b) and hmac.compare_digest(a.encode(), b.encode())


def pass_():
    """What a signed-in browser carries. Not the form key itself, because cookies are shared between ports."""
    return hmac.new(token().encode(), b"browser", "sha256").hexdigest()


class Pages:
    def __init__(self, store):
        self.s = store
        self.names = {p["slug"]: p["name"] for p in store.projects()}

    def form(self, action, inside, cls=""):
        return '<form method="post" action="%s" class="%s"><input type="hidden" name="key" value="%s">%s</form>' % (e(action), cls, e(token()), inside)

    def button(self, action, label, main=False, **fields):
        hidden = "".join('<input type="hidden" name="%s" value="%s">' % (e(k), e(v)) for k, v in fields.items())
        return self.form(action, '%s<button%s>%s</button>' % (hidden, ' class="main"' if main else "", e(label)), "in")

    def nav(self, here=""):
        here = "/more" if here in [m[0] for m in MORE] else here
        n = len(self.pending())
        return "".join('<a href="%s"%s>%s%s</a>' % (u, ' aria-current="page"' if u == here else "", t, " <b>%d</b>" % n if u == "/mine" and n else "") for u, t in NAV)

    def page(self, title, here, body, idea=None, wide=False):
        """Every page: the work on the left and the conversation on the right, about this idea or about everything."""
        parts = self.parts()
        return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                '<title>%s · CoFounder</title><link rel="stylesheet" href="/style.css"><script src="/app.js" defer></script></head><body>'
                '<header><a class="brand" href="/">%s CoFounder</a><nav id="nav" aria-label="Pages">%s</nav><div id="team">%s</div><div id="mac">%s</div></header>'
                '<div class="shell"><main id="main"%s>%s</main>%s</div><div id="toast" role="status" hidden></div></body></html>'
                % (e(title), harbour.MARK, self.nav(here), parts["team"], parts["mac"], ' class="widep"' if wide else "", body, self.chat(idea)))

    # --- the parts that change by themselves. /live sends each again when it is different.
    def parts(self):
        jobs = self.s.working()
        on = {("desk" if j["agent"] == "talk" and not j["idea"] else j["agent"]) for j in jobs}
        team = "".join('<a href="/agents#%s" title="%s%s" aria-label="%s" class="c%d%s">%s</a>' % (a, t, ", working now" if a in on else "", t, HUE[a], " on" if a in on else "", harbour.glyph(a)) for a, t in TEAM.items())
        why, busy = mac(self.s), [j for j in jobs if j["agent"] != "talk"]
        doing = bool(busy) or bool(self.s.get("doing"))
        left = ["%s <b>%d%%</b>" % (who, min(w[1] for w in week)) for who, week, _, _ in self.limits() if week]
        state = "<span>%s</span>%s" % ("Working" if doing else "Paused" if self.s.get("paused") else "Idle", '<a href="/settings" title="Left of this week">Week left: %s</a>' % " · ".join(left) if left else "")
        return {"team": team, "mac": state, "now": self.now(busy, doing, why), "flow": self.flow(), "beam": harbour.BEAM if doing else "", "quota": self.quota(), "week": self.week()}

    def limits(self):
        """(engine, its weekly limits, its short limits, when they were read) for both engines."""
        for who, key, at in (("Antigravity", "agy", "quota_at"), ("Claude", "claude", "quota_at:claude")):
            found = json.loads(self.s.get("limits:" + key) or "[]")
            yield who, [x for x in found if "week" in x[0].lower()], [x for x in found if "week" not in x[0].lower()], self.s.get(at)

    def week(self):
        """How much of the week each engine has left, readable at a glance."""
        b = []
        for who, week, short, at in self.limits():
            if not week:
                b.append('<div class="box"><h3>%s</h3><p class="dim">Not read yet</p></div>' % who)
                continue
            _, left, again = min(week, key=lambda x: x[1])
            soon = "".join('<span class="dim">Short limit: %d%% left%s</span>' % (n, ", full again " + e(t) if t else "") for _, n, t in short)
            b.append('<div class="box"><h3>%s</h3><p><b class="big">%d%%</b> of the week left</p><progress max="100" value="%d" aria-label="%s, week left"></progress><span class="dim">%s</span>%s</div>' % (
                who, left, left, who, ("Full again %s" % e(again) if again else ""), soon))
        return "".join(b)

    def now(self, jobs, doing, why):
        """Who is working on what, step by step."""
        b = []
        for j in jobs:
            idea = self.s.idea(j["idea"]) if j["idea"] else None
            b.append('<div class="box now"><div class="top"><div class="who"><span class="face c%d">%s</span><b>%s <span>on %s</span></b></div><span class="dim" data-since="%d"></span></div><p>%s</p><ol class="steps">%s</ol></div>' % (
                HUE.get(j["agent"], 0), harbour.glyph(j["agent"] if j["agent"] in TEAM else "scan"), e(TEAM.get(j["agent"], j["agent"])), e(self.names.get(j["project"], "all projects")), datetime.datetime.fromisoformat(j["at"]).timestamp(),
                e((idea["pitch"] or idea["title"]) if idea else (engine.AGENTS[j["agent"]][1] + (": " + j["division"].replace("-", " ") if j["division"] else ""))), "".join("<li>%s</li>" % e(x) for x in plain_steps(j["steps"])[-3:])))
        if doing:
            stop = '<p class="dim">Stopping after this step.</p>' if self.s.get("stop") else self.button("/stop", "Stop after this step")
            return "".join(b) + ('<p class="dim">%s</p>' % e(self.s.get("doing")) if self.s.get("doing") else "") + stop
        q = engine.build_queue(self.s)
        stalls = [x for x in (self.stall(i, "home") for i in q) if x]
        if stalls:
            return "".join(stalls[:3]) + ('<p class="dim">And %d more waiting for the same reason.</p>' % (len(stalls) - 3) if len(stalls) > 3 else "")
        hold = engine.on_hold(self.s)
        nxt = [] if hold else engine.due(self.s)
        acts = (self.complete(q[0], True) + (self.button("/complete-all", "Complete all %d now" % len(q)) if len(q) > 1 else "") + self.button("/idea/%d/builder" % q[0]["id"], "Let %s build it" % other(engine.builder(self.s, q[0])), to=other(engine.builder(self.s, q[0])), back="home") if q else "") + (self.button("/project/%s/review" % nxt[0], "Review %s now" % self.names[nxt[0]], back="home") if nxt else "")
        line = "Next for %s: %s." % (engine.builder(self.s, q[0]), q[0]["pitch"] or q[0]["title"]) if q else hold + "." if hold else "Next review: %s." % self.names[nxt[0]] if nxt else "Every project was reviewed this week."
        return '<div class="box"><b>The team is waiting</b><p>%s %s</p><div class="acts">%s</div></div>' % (e(line), e(why + "." if why else "It starts within two minutes."), acts)

    def flow(self):
        """Every piece of work, by how far it has come."""
        s, left = self.s, self.waiting()
        task = lambda i, extra="": '<div class="task c%d"><a href="/idea/%d"><span class="dim">%s%s</span>%s</a>%s</div>' % (self.hue(i["project"]), i["id"], e(self.names.get(i["project"], i["project"])), e(" · " + extra) if extra else "", e(i["pitch"] or i["title"]), self.complete(i))
        props = [i for i in left if i["status"] == "proposed"]
        going = [(i, self.where(i, n)) for n, i in enumerate(engine.build_queue(s))]
        for i in s.ideas("approved"):
            if i["kind"] == "people":
                st = json.loads(i["steps"])
                going.append((i, "you: %d of %d steps done" % (sum(x["done"] for x in st), len(st))))
        check = [(i, "%d to decide" % len(json.loads(i["found"])) if i["found"] != "[]" else "ready") for i in s.ideas("built")] + [(i, "already done?" if done_before(i) else "could not be built") for i in s.ideas("build_failed")]
        live = [(i, "live since " + day(i["shipped"])) for i in s.ideas("shipped")] + [(i, i["outcome"][:60]) for i in s.ideas("measured")]
        stages = (("Decide", [(i, "") for i in props], "Nothing to decide"), ("In progress", going, "Nothing accepted yet"), ("Ready for you to check", check, "No finished builds"), ("Live and measured", live, "Results appear 14 days after something goes live"))
        out = []
        for name, rows, none in stages:
            more = '<a class="dim" href="/%s">%d more</a>' % ("decide" if name == "Decide" else "builds", len(rows) - 8) if len(rows) > 8 else ""
            out.append('<section class="stage"><h3>%s<span>%d</span></h3>%s%s</section>' % (name, len(rows), "".join(task(*x) for x in rows[:8]) or '<div class="none">%s</div>' % none, more))
        return "".join(out)

    def building(self, i):
        return self.s.get("doing").startswith("Building #%d " % i["id"])

    def where(self, i, n):
        """Where an accepted idea stands: being built, pressed and waiting, or its place in the queue."""
        if self.building(i):
            return "being built: " + engine.PHASES.get(json.loads(i["build"] or "{}").get("phase", ""), "starting")
        held = engine.stuck(self.s, i)
        if held:
            return "%s at %s" % ("continues" if self.s.get("resume:%d" % i["id"]) else "can continue", engine.clock(held[1]))
        return "starts as soon as the builder is free" if i["id"] in engine.rushed(self.s) else engine.builder(self.s, i) + (", next in line" if n == 0 else ", number %d" % (n + 1))

    def stall(self, i, back=""):
        """A limit stands in the way: why, and your two ways on. Nothing when there is none."""
        held = engine.stuck(self.s, i) if i["status"] == "approved" and i["kind"] == "code" else None
        if not held:
            return ""
        why, until = held
        at, here = engine.clock(until), "/idea/%d/" % i["id"]
        planned = self.s.get("resume:%d" % i["id"])
        ways = "".join(self.button(here + "go", "Use %s now" % label, n == 0, model=m, back=back) for n, (m, label) in enumerate(engine.ways_on(self.s, i)))
        later = self.button(here + "wait", "Do not continue by itself", on=0, back=back) if planned else self.button(here + "wait", "Continue at " + at, on=1, back=back)
        return '<div class="box stall"><b>%s until %s</b><p>%s</p><p>%s</p><div class="acts">%s%s</div></div>' % (
            e(why), e(at), e(i["pitch"] or i["title"]), "It continues by itself at %s, if this Mac is awake." % e(at) if planned else "It waits for you. Nothing done so far is lost.", ways, later)

    def complete(self, i, main=False):
        """The one button that finishes this task, or nothing when it is already on its way or needs your eyes first."""
        st, code, found = i["status"], i["kind"] == "code", len(json.loads(i["found"]))
        if self.building(i) or i["id"] in engine.rushed(self.s) or not code and st not in ("approved", "proposed") or not (self.s.project(i["project"]) or {}).get("send_ok") or st == "approved" and code and engine.stuck(self.s, i):
            return ""
        label = {"proposed": "Accept and complete now" if code else "Accept, we will do it", "approved": "Complete now" if code else "Mark as complete", "built": "Fix all %d now" % found if found else "",
                 "build_failed": "Yes, it is done" if done_before(i) else "Try again now"}.get(st)
        return self.button("/idea/%d/complete" % i["id"], label, main) if label else ""

    def finish(self, i):
        s, n = self.s, i["id"]
        if not self.complete(i):
            raise Problem("This one is already on its way, or has moved on.")
        if i["kind"] == "people" and i["status"] == "proposed":  # people do the work: accepting gives them the checklist
            self.change_idea(i, "decide", {"do": "accept", "note": i["reason"]})
            return "/"
        if i["kind"] == "people" or done_before(i):
            s.update(n, steps=json.dumps([dict(x, done=True) for x in json.loads(i["steps"])]))
            engine.Engine(s).ship(i)
            return "/"
        if i["status"] in ("proposed", "build_failed"):
            self.change_idea(i, "decide", {"do": "accept", "note": i["reason"]})
        elif i["status"] == "built" and not engine.Engine(s).fix(i, list(range(len(json.loads(i["found"]))))):
            raise Problem("This idea has moved on.")
        engine.rush(s, n)
        start("rush")
        return "/"

    def hue(self, slug):
        """Each project keeps one colour everywhere."""
        return sorted(self.names).index(slug) % 10 if slug in self.names else 0

    def boats(self):
        rows = [(len(self.s.ideas("proposed", "built", project=p["slug"])), p) for p in self.s.projects() if p["enabled"]]
        rows.sort(key=lambda x: (-x[0], not x[1]["reviewed"], x[1]["name"].lower()))
        return [("/project/" + p["slug"], p["name"], self.hue(p["slug"]), bool(p["reviewed"]), n) for n, p in rows]

    def home(self):
        s, n = self.s, len(self.pending())
        parts = self.parts()
        b = ['<div class="hero %s">%s<div class="say"><h1>%s</h1>%s</div></div>' % (
                 harbour.sky(now().hour), harbour.scene(self.boats(), now().hour, bool(parts["beam"])), "%d thing%s waiting for you" % (n, "" if n == 1 else "s") if n else "Nothing needs you right now",
                 '<div class="acts"><a class="btn main" href="/mine">Open my list</a><a class="btn talkto" href="#chat">Talk to CoFounder</a></div>' if n else ""), self.alerts(),
             '<h2>Working now</h2><div id="now">%s</div><h2>Left this week</h2><div id="week">%s</div><h2>From idea to result</h2><div id="flow" class="flow">%s</div><h2>Your projects</h2><div class="map">' % (parts["now"], parts["week"], parts["flow"])]
        refresh(s)
        for p in s.projects():
            n, r = len(s.ideas("proposed", project=p["slug"])), s.one("SELECT note FROM reviews WHERE project=? AND note!='' ORDER BY id DESC", p["slug"])
            if not p["enabled"]:
                line, act = "Switched off", ""
            elif not p["send_ok"]:
                line, act = "Private. Its code has not been read.", '<a href="/projects#private">Choose what it may read</a>'
            elif not p["reviewed"]:
                line, act = "Not reviewed yet", self.button("/project/%s/review" % p["slug"], "Review now", back="home")
            else:
                line, act = "%s · reviewed %s" % ("%d to decide" % n if n else "Nothing to decide", day(p["reviewed"])), ""
            b.append('<div class="box">%s<h3><a href="/project/%s">%s</a></h3><span>%s</span><span class="dim">%s</span>%s</div>' % (harbour.icon(self.hue(p["slug"]), bool(p["reviewed"] and p["enabled"])), e(p["slug"]), e(p["name"]), e(line), e(self.health(p)), act))
        return self.page("Home", "/", "".join(b) + "</div>", wide=True)

    # --- the conversation
    def messages(self, i):
        key, here = i["id"] if i else 0, "/idea/%d" % i["id"] if i else "/desk"
        said, can = self.s.talk(key), engine.offers(i) if i else engine.desk_offers(self.s)
        b = []
        for m in said[-60:]:
            steps = plain_steps(json.loads(m["steps"]))
            looked = '<details><summary>What it checked</summary><ol class="steps">%s</ol></details>' % ("".join("<li>%s</li>" % e(x) for x in steps)) if steps else ""
            if m["who"] == "error":
                b.append('<div class="warn">%s</div>' % e(m["text"]))
                continue
            b.append('<div class="msg%s">%s%s</div>' % (" you" if m["who"] == "you" else "", looked, e(m["text"])))
            if m["used"]:
                b.append('<p class="dim">You chose: %s</p>' % e(m["used"]))
            elif m["offer"] in can and m is said[-1]:
                b.append('<div class="offer">%s%s</div>' % ('<div class="dim">This is what will be recorded</div><p>%s</p>' % e(m["note"]) if m["note"] else "", self.button(here + "/offer", can[m["offer"]][0], True, m=m["id"])))
        asks = [x for x in (BUILT_ASKS if i and i["status"] == "built" else ASKS if i else DESK_ASKS) if x not in [m["text"] for m in said[-12:]]]
        tail = '<div id="asks">%s</div>' % "".join('<button form="ask" name="quick" value="%s" data-ask="%s" formnovalidate>%s</button>' % (e(x), e(x), e(x)) for x in asks) if asks and not live.HUB.busy(key) else ""
        agent = "talk" if i else "desk"
        held = engine.spent(self.s, setting(self.s, "model_" + agent))
        if held:
            others = [[m, n] for m, n in CLAUDE_MODELS[:2] + [["gemini-helium-low", "Antigravity"]] if not engine.spent(self.s, m)]
            tail = '<div class="offer"><p>%s until %s.</p>%s</div>' % (e(held[0]), e(engine.clock(held[1])), "".join(
                self.button("/agent/%s/model" % agent, "Talk with " + n, k == 0, model=m, back="/idea/%d" % i["id"] if i else "/") for k, (m, n) in enumerate(others)))
        return '<div id="msgs">%s<div id="live" role="status"></div>%s</div>' % ("".join(b), tail)

    def chat(self, i=None):
        here = "/idea/%d" % i["id"] if i else "/desk"
        return ('<aside id="chat" data-key="%d" aria-label="Conversation"><div class="about"><span class="face c%d">%s</span><div><b>%s</b><span class="dim">%s</span><a class="dim" href="/agents#%s">%s, change</a></div></div>%s'
                '<form id="ask" method="post" action="%s/say"><input type="hidden" name="key" value="%s"><textarea id="say" name="text" maxlength="4000" required aria-label="Your message" placeholder="%s"></textarea>'
                '<div class="acts"><span class="dim">It advises, you decide</span><span><button type="button" id="stop" hidden>Stop</button><button class="main" id="send">Send</button></span></div></form></aside>') % (
            i["id"] if i else 0, HUE["talk" if i else "desk"], harbour.glyph("talk" if i else "desk"), "Talking about this idea" if i else "Your chief of staff", e(i["pitch"] or i["title"]) if i else "Knows every project and what comes next", "talk" if i else "desk", self.model_name(setting(self.s, "model_talk" if i else "model_desk")), self.messages(i), here, e(token()),
            "Ask, push back, or change the plan" if i else "Ask anything, or say what you want done")

    def model_name(self, model):
        return e(dict(json.loads(self.s.get("models:agy") or "[]") or AGY_MODELS, **dict(CLAUDE_MODELS)).get(model, model))

    def alerts(self):
        out = []
        for who in ("agy", "claude"):
            if self.s.get("blocked:" + who):
                out.append(self.s.get("blocked:" + who))
        priv = [p["name"] for p in self.s.projects() if p["enabled"] and not p["send_ok"]]
        text = "".join('<div class="warn">%s</div>' % e(x) for x in out)
        if priv:
            text += '<div class="warn">Private, so not reviewed until you allow their code to go to Antigravity: %s. <a href="/projects">Decide</a></div>' % e(", ".join(priv))
        return text

    def status(self):
        doing = self.s.get("doing") or engine.why_wait(self.s)
        if not doing:
            nxt = engine.due(self.s)
            doing = engine.on_hold(self.s) or ("Next: %s" % self.names[nxt[0]] if nxt else "Everything is up to date")
        return '<p class="dim">%s</p>' % e(doing)

    # --- the home page: one thing at a time
    def waiting(self):
        """What needs you today, most useful first: finished builds, then ideas you have not put off until tomorrow."""
        today = now().date().isoformat()
        return [i for i in self.s.ideas("built") + self.s.ideas("proposed") if i["later"] <= today]

    def facts(self, i):
        size = lambda n, words: words[0] if n <= 2 else words[1] if n == 3 else words[2]
        out = [size(i["impact"], ("Small gain", "Useful gain", "Big gain")), size(i["effort"], ("small job", "a day or two", "big job")).capitalize(),
               size(i["confidence"], ("Weak evidence", "Fair evidence", "Strong evidence"))] if i["impact"] else []
        if i["kind"] != "code":
            out.append("You or your team do it")
        return '<ul class="facts">%s</ul>' % "".join("<li>%s</li>" % x for x in out)

    def flash(self, did):
        i = self.s.idea(did)
        if not i or i["decided"][:10] != now().date().isoformat() and i["later"] <= now().date().isoformat():
            return ""
        said = {"approved": "Accepted. " + (self.turn(i) if i["kind"] == "code" else "It is on your list below."), "rejected": "Declined. CoFounder will learn from that.",
                "proposed": "Kept for tomorrow.", "built": "Kept for tomorrow."}.get(i["status"])
        if not said:
            return ""
        undo = self.button("/idea/%d/undo" % did, "Undo") if i["status"] in ("proposed", "built", "approved", "rejected") and not i["build"] and (i["status"] != "rejected" or not i["branch"]) else ""
        return '<div class="flash" role="status"><p>%s</p>%s</div>' % (said, undo)

    def turn(self, i):
        ahead = [x["id"] for x in engine.build_queue(self.s)]
        n = ahead.index(i["id"]) if i["id"] in ahead else 0
        who = engine.builder(self.s, i)
        return "%s builds it next." % who if not n else "%s builds it after %d other%s." % (who, n, "" if n == 1 else "s")

    def tell(self):
        """One box to say anything, to one project or to all of them."""
        opts = '<option value="">All projects</option>' + "".join('<option value="%s">%s</option>' % (e(k), e(v)) for k, v in sorted(self.names.items(), key=lambda x: x[1].lower()))
        return '<h2>Tell CoFounder something</h2><p class="dim">A rule, a priority, something it got wrong. Every agent reads it from the next run.</p>' + self.form(
            "/tell", '<label for="tell">Your remark</label><textarea id="tell" name="text" maxlength="2000" required></textarea><label for="about">About</label><select id="about" name="about">%s</select>'
                     '<div class="acts"><button>Send remark</button></div>' % opts)

    def decide_page(self, did=0):
        s, left = self.s, self.waiting()
        done = s.one("SELECT COUNT(*) n FROM ideas WHERE decided>=? AND status IN ('approved','rejected')", now().date().isoformat())["n"]
        b = [self.flash(did) if did else ""]
        for who in ("agy", "claude"):
            if s.get("blocked:" + who):
                b.append('<div class="warn">%s</div>' % e(s.get("blocked:" + who)))
        if left:
            i = left[0]
            b.append('<div class="top"><b>%s</b><span class="dim">%s</span></div><progress max="%d" value="%d" aria-label="Decided today"></progress>' % (
                "%d of %d" % (done + 1, done + len(left)), "last one" if len(left) == 1 else "%d after this" % (len(left) - 1), done + len(left), done))
            b.append(self.built_card(i) if i["status"] == "built" else self.card(i))
        else:
            b.append(self.all_done(done))
        b.append(self.your_steps())
        priv = [p["name"] for p in s.projects() if p["enabled"] and not p["send_ok"]]
        if priv and not left:
            b.append("<h2>Not looked at yet</h2><p>%s: private, so CoFounder has not read their code.</p><div class=\"acts\"><a class=\"btn\" href=\"/projects#private\">Choose what it may read</a></div>" % e(", ".join(priv)))
        return self.page("Decide", "/decide", "".join(b), idea=left[0] if left else None)

    def card(self, i):
        yes = "Yes, build it" if i["kind"] == "code" else "Yes, we will do this"
        why = "".join('<button name="do" value="no%d" formnovalidate>%s</button>' % (n, e(x)) for n, x in enumerate(REASONS))
        ask = ('<div class="acts"><button class="main" name="do" value="accept">%s</button>%s<button name="do" value="later">Tomorrow</button></div>'
               '<details%s><summary>Add a remark</summary><label for="note">%s</label><textarea id="note" name="note" maxlength="4000">%s</textarea></details>'
               '<details><summary>No, because…</summary><div class="why">%s</div></details>') % (
                   yes, '<button name="do" value="now">Yes, and do it now</button>' if i["kind"] == "code" else "", " open" if i["reason"] else "",
                   "What to change, what to watch out for" if i["kind"] == "code" else "Who does it, by when", e(i["reason"]), why)
        return '<article class="card">%s<h1>%s</h1>%s%s<div class="acts talkto"><a class="btn" href="#chat">Talk it over first</a></div>%s%s</article>' % (
            self.water(i), e(i["pitch"] or i["title"]), self.plain(i), self.facts(i), self.form("/idea/%d/decide" % i["id"], ask), self.technical(i))

    def technical(self, i, more=""):
        """Everything an engineer would ask for, out of the way."""
        return '<details><summary>For your developer</summary><p class="dim">#%d %s</p>%s<p class="dim">How we will know it worked: %s</p>%s</details>' % (
            i["id"], e(i["title"]), more, self.moves(i), self.evidence(i))

    def water(self, i, more=""):
        return '<div class="water">%s<b>%s%s</b></div>' % (harbour.strip(self.hue(i["project"]), now().hour), e(self.names.get(i["project"], i["project"])), more)

    def plain(self, i):
        """The idea in the founder's words: the moment it goes wrong, the same moment put right, and the catch while it is still a choice."""
        done = i["status"] in ("built", "shipped", "measured")
        rows = [("was", "The problem", i["cost"] or i["problem"]), ("fine", "With this change" if done else "If we fix it" if i["gain"] or i["problem"] else "What you asked for", i["gain"] or i["proposal"])]
        return '<div class="story">%s</div>%s' % ("".join('<div class="%s"><b>%s</b><p>%s</p></div>' % (c, k, e(v)) for c, k, v in rows if v),
                                                  "" if done else "".join('<p class="catch"><b>%s</b> %s</p>' % (k, e(v)) for k, v in (("What we would do:", i["plan"]), ("The catch:", i["doubt"])) if v))

    def told(self, i):
        return json.loads(i["told"] or "{}")

    def problems(self, i):
        """[(number, title, when, level)], what matters most first."""
        plain, out = self.told(i).get("problems", {}), []
        for n, x in enumerate(json.loads(i["found"])):
            w = plain.get(x, {})
            out.append((n, w.get("title") or short(x), w.get("when", ""), w.get("level", "")))
        return sorted(out, key=lambda x: list(LEVELS).index(x[3]) if x[3] in LEVELS else 0)

    def verdict(self, i):
        """One line that says where a finished build stands."""
        left = self.problems(i)
        first, n = sum(x[3] == "fix" for x in left), len(left)
        proven = "This project has no checks that run here, so try it yourself first." if "Checks that passed: none" in i["build_note"] else "Some of the project's checks could not prove it." if "Not proven, because" in i["build_note"] else "The project's own checks passed."
        if not n:
            return "Ready when you are", "The reviewer found no problems. " + proven
        if first or any(not x[3] for x in left):
            k = first or n
            return "Almost there", "%d thing%s to fix first%s. %s" % (k, "" if k == 1 else "s", ", %d can wait" % (n - k) if n > k else "", proven)
        return "Good to go", "%d small or rare problem%s left. You can fix %s now or leave %s. %s" % ((n,) + (("", "it", "it") if n == 1 else ("s", "them", "them")) + (proven,))

    def built_card(self, i):
        return ('<article class="card">%s<h1>%s</h1><div class="verdict"><h2>%s</h2><p>%s</p></div><div class="acts"><a class="btn main" href="/idea/%d">Check it</a>%s</div></article>') % (
            self.water(i, ", finished"), e(i["pitch"] or i["title"]), *self.verdict(i), i["id"], self.button("/idea/%d/later" % i["id"], "Tomorrow"))

    def all_done(self, done):
        s, count = self.s, lambda *st: len(self.s.ideas(*st))
        code = engine.build_queue(s)
        hold = engine.on_hold(s)
        nxt = [self.names[x] for x in engine.due(s) if x in self.names]
        b = ['<article class="card"><div class="water">%s</div><h1>%s</h1>' % (harbour.strip(4, now().hour), "That is everything for today" if done else "Nothing needs you right now")]
        if done:
            b.append("<p>You made %d decision%s.</p>" % (done, "" if done == 1 else "s"))
        b.append("<h3>What happens next</h3><p>%s</p>" % (
            "%s builds “%s” when the Mac is idle and plugged in. You will see it here when it is ready.%s" % (engine.builder(s, code[0]), e(code[0]["pitch"] or code[0]["title"]), " %d more after it, %d a day at most." % (len(code) - 1, setting(s, "builds_per_day")) if len(code) > 1 else "") if code else
            e(hold) + "." if hold else
            "CoFounder reviews %s next, when the Mac is idle and plugged in." % e(nxt[0]) if nxt else "Every project was reviewed this week. The next round starts by itself."))
        b.append('<p class="dim">So far: %d accepted, %d built, %d live, %d measured.</p></article>' % (count(*engine.ACCEPTED), count("built"), count("shipped", "measured"), count("measured")))
        good = [i for i in s.ideas("measured") if i["outcome"].startswith("better")]
        if good:
            b.append("<h2>What your decisions changed</h2>" + "".join('<div class="row"><div>%s<span class="good">%s</span></div></div>' % (self.head(i), e(i["outcome"])) for i in good[-3:]))
        return "".join(b)

    def your_steps(self):
        """The next step of everything you said you would do."""
        b = []
        for i in self.s.ideas("approved"):
            steps = json.loads(i["steps"]) if i["kind"] == "people" else []
            if not steps:
                continue
            n = next((n for n, x in enumerate(steps) if not x["done"]), None)
            what = ('<b>%s</b><br><span class="dim">%d of %d done · <a href="/idea/%d">%s</a></span>' % (e(steps[n]["text"]), sum(x["done"] for x in steps), len(steps), i["id"], e(i["pitch"] or i["title"]))
                    if n is not None else '<b>All steps are done</b><br><span class="dim"><a href="/idea/%d">%s</a></span>' % (i["id"], e(i["pitch"] or i["title"])))
            b.append('<div class="row"><div>%s</div>%s</div>' % (what, self.button("/idea/%d/tick" % i["id"], "Done", n=n, back="today") if n is not None else self.button("/idea/%d/shipped" % i["id"], "Start measuring")))
        return "<h2>Your next steps</h2>" + "".join(b) if b else ""

    def pending(self):
        """Everything that waits for the founder, in the order to do it: (group, what, why, button)."""
        s, out = self.s, []
        link = lambda href, text: '<a class="btn" href="%s">%s</a>' % (href, text)
        name = lambda i: i["pitch"] or i["title"]
        where = lambda i: self.names.get(i["project"], i["project"])
        for who in ("agy", "claude"):
            if s.get("blocked:" + who):
                out.append(("Unblock", s.get("blocked:" + who), "Work stands still until this is done", link("/settings", "Open")))
        for i in s.ideas("approved"):
            if i["kind"] == "code" and not s.get("resume:%d" % i["id"]) and engine.stuck(s, i):
                out.append(("Unblock", name(i), where(i) + " · a limit ran out. Choose how to go on", link("/idea/%d" % i["id"], "Choose")))
        for i in s.ideas("build_failed"):
            out.append(("Unblock", name(i), where(i) + (" · looks already done. Confirm it" if done_before(i) else " · could not be built. Try again or drop it"), link("/idea/%d" % i["id"], "Open")))
        for i in (x for x in self.waiting() if x["status"] == "built"):
            out.append(("Check", name(i), "%s · %s" % (where(i), self.verdict(i)[0].lower()), link("/idea/%d" % i["id"], "Check it")))
        for x in s.todos():
            out.append(("Do", x["text"], self.names.get(x["project"], "Your own"), self.button("/mine/%d/done" % x["id"], "Done")))
        for i in s.ideas("approved"):
            steps = json.loads(i["steps"]) if i["kind"] == "people" else []
            n = next((n for n, x in enumerate(steps) if not x["done"]), None)
            if n is not None:  # only the next step: the rest comes when it is done
                out.append(("Do", steps[n]["text"], "%s · step %d of %d" % (where(i), n + 1, len(steps)), self.button("/idea/%d/tick" % i["id"], "Done", n=n, back="mine")))
            elif steps:
                out.append(("Do", name(i), where(i) + " · all steps are done", self.button("/idea/%d/shipped" % i["id"], "Start measuring")))
        for i in (x for x in self.waiting() if x["status"] == "proposed"):
            out.append(("Decide", name(i), where(i), link("/idea/%d" % i["id"], "Decide")))
        priv = [p["name"] for p in s.projects() if p["enabled"] and not p["send_ok"]]
        if priv:
            out.append(("Decide", "May CoFounder read %s?" % (priv[0] if len(priv) == 1 else "%d private projects" % len(priv)), ", ".join(priv), link("/projects#private", "Choose")))
        return out

    def mine(self):
        """What is pending on the founder's side, in one place."""
        s, todo = self.s, self.pending()
        row = lambda x: '<div class="row"><div><b>%s</b><br><span class="dim">%s</span></div>%s</div>' % (e(x[1]), e(x[2]), x[3])
        b = ["<h1>My list</h1>", '<p class="dim">%s</p>' % ("%d thing%s waiting for you. One at a time." % (len(todo), "" if len(todo) == 1 else "s") if todo else "Nothing is waiting for you.")]
        if todo:
            b.append('<div class="box first"><span class="dim">Start with this</span>%s</div>' % row(todo[0]))
        opts = '<option value="">No project</option>' + "".join('<option value="%s">%s</option>' % (e(k), e(v)) for k, v in sorted(self.names.items(), key=lambda x: x[1].lower()))
        b.append(self.form("/mine/add", '<label for="todo">Add something you need to do</label><div class="adder"><input id="todo" type="text" name="text" maxlength="300" required><select name="about" aria-label="Project">%s</select><button>Add</button></div>' % opts))
        for group, title in (("Unblock", "Unblock the team"), ("Check", "Check what is finished"), ("Do", "Do yourself"), ("Decide", "Decide")):
            rows = [x for x in todo[1:] if x[0] == group]
            if rows:
                b.append("<h2>%s</h2>%s" % (title, "".join(map(row, rows))))
        later = [i for i in s.ideas("built", "proposed") if i["later"] > now().date().isoformat()]
        if later:
            b.append('<details><summary>Put off until later (%d)</summary>%s</details>' % (len(later), "".join('<div class="row"><div>%s</div></div>' % self.head(i) for i in later)))
        done = s.rows("SELECT * FROM todos WHERE done>=? ORDER BY done DESC LIMIT 30", engine.ago(days=7))
        if done:
            b.append('<details><summary>Done this week (%d)</summary>%s</details>' % (len(done), "".join('<div class="row"><div>%s</div>%s</div>' % (e(x["text"]), self.button("/mine/%d/undo" % x["id"], "Undo")) for x in done)))
        return self.page("My list", "/mine", "".join(b))

    def more(self):
        return self.page("More", "/more", "<h1>More</h1>%s%s" % (self.status(), "".join('<div class="row"><div><h3><a href="%s">%s</a></h3><span class="dim">%s</span></div></div>' % m for m in MORE)))

    def head(self, i):
        return '<div class="dim">%s</div><h3><a href="/idea/%d">%s</a></h3>' % (e(self.names.get(i["project"], i["project"]) + ("" if i["kind"] == "code" else " · needs people")), i["id"], e(i["pitch"] or i["title"]))

    def moves(self, i):
        p = self.s.project(i["project"])
        return e("%s. %s" % (sense.meaning(p, i["metric"]) if i["metric"] != sense.BY_HAND else "Checked by hand", i["expected"]))

    def evidence(self, i):
        rows = [("Problem", i["problem"]), ("Evidence", i["evidence"]), ("Proposal", i["proposal"]), ("Smaller version", i["sharper"]), ("Second opinion", i["critic"]), ("Source", i["source"]),
                ("Scores", "impact %d, confidence %d, effort %d (of 5)" % (i["impact"], i["confidence"], i["effort"]))]
        return "<dl>%s</dl>" % "".join("<dt>%s</dt><dd>%s</dd>" % (k, e(v)) for k, v in rows if v)

    def decide(self, i, accept="Accept"):
        # Reject needs the notes box filled in; Accept skips that check.
        return self.form("/idea/%d/decide" % i["id"], '<label for="n%d">Notes (a reason is required to reject)</label><textarea id="n%d" name="note" maxlength="4000" required>%s</textarea>'
                         '<div class="acts"><button class="main" name="do" value="accept" formnovalidate>%s</button><button name="do" value="reject">Reject</button></div>'
                         % (i["id"], i["id"], e(i["reason"] if i["status"] != "expired" else ""), accept))

    def checklist(self, i):
        items = "".join(self.form("/idea/%d/tick" % i["id"], '<input type="hidden" name="n" value="%d"><div class="row"><div>%s%s</div><button>%s</button></div>'
                                  % (n, "Done: " if x["done"] else "", e(x["text"]), "Undo" if x["done"] else "Done")) for n, x in enumerate(json.loads(i["steps"])))
        return items + '<div class="acts">%s</div>' % self.button("/idea/%d/shipped" % i["id"], "All done, start measuring", True)

    # --- pages
    def ideas(self):
        s = self.s
        top = s.ideas("proposed")
        b = ["<h1>Ideas</h1>", self.status(), self.alerts(), "<h2>For you to decide (%d)</h2>" % len(top)]
        for i in top:
            b.append('<div class="row"><div>%s</div></div>' % self.head(i))
        if not top:
            b.append("<p>Nothing is waiting for you.</p>")
        people = [i for i in s.ideas("approved") if i["kind"] == "people"]
        if people:
            b.append("<h2>Checklists</h2>")
            b += ['<div class="box">%s%s</div>' % (self.head(i), self.checklist(i)) for i in people]
        code = [i for i in s.ideas("approved") if i["kind"] == "code"]
        if code:
            b.append("<h2>Accepted, waiting to be built</h2>")
            b += ['<div class="row"><div>%s</div>%s</div>' % (self.head(i), self.complete(i)) for i in code]
        old = [i for i in reversed(s.rows("SELECT * FROM ideas WHERE status IN ('rejected','expired','killed','parked') ORDER BY id"))][:60]
        if old:
            b.append("<h2>Earlier</h2><details><summary>Rejected, expired and killed (%d)</summary>%s</details>" % (
                len(old), "".join('<div class="row"><div>%s<span class="dim">%s%s</span></div></div>' % (self.head(i), STATUS[i["status"]], ": " + e(i["reason"])[:300] if i["reason"] else "") for i in old)))
        return self.page("Ideas", "/ideas", "".join(b))

    def idea(self, i):
        p, st, code = self.s.project(i["project"]), i["status"], i["kind"] == "code"
        name = i["pitch"] or i["title"]
        if st == "proposed":
            return self.page(name, "/decide", self.card(i), idea=i)
        b = ['<article class="card">%s<h1>%s</h1>' % (self.water(i, ", " + {"built": "ready for you to check", "build_failed": "not built"}.get(st, STATUS[st][0].lower() + STATUS[st][1:])), e(name)), self.plain(i), self.stall(i)]
        if i["outcome"]:
            b.append('<div class="verdict"><h2>Result</h2><p>%s</p></div>' % e(i["outcome"]))
        if st == "built":
            b.append(self.built(i, p))
        elif done_before(i):
            b.append('<div class="verdict"><h2>This looks already done</h2><p>The builder found it in the project and changed nothing.</p></div><div class="acts">%s</div><details><summary>Where it found it</summary><pre>%s</pre></details>' % (
                self.button("/idea/%d/shipped" % i["id"], "Yes, it is done", True), e(i["build_note"])))
        elif st == "build_failed":
            b.append('<div class="verdict"><h2>It did not work out</h2><p>%s</p></div>' % e(self.told(i).get("done") or "The builder could not finish this. Your project was not changed."))
        elif st == "approved" and code:
            ahead = [x["id"] for x in engine.build_queue(self.s)]
            if not engine.stuck(self.s, i):
                where = self.where(i, ahead.index(i["id"]) if i["id"] in ahead else 0)
                again = json.loads(i["build"] or "{}").get("was")
                b.append('<div class="verdict"><h2>%s</h2><p>%s</p></div>' % ("Sent back for a fix" if again else "On its way", e(("It was built, and you asked for a change. " if again else "") + where[0].upper() + where[1:] + ".")))
        elif st == "approved":
            b.append("<h2>Your steps</h2>" + self.checklist(i))
        if st != "built" and self.complete(i) and not done_before(i):
            b.append('<div class="acts">%s</div>' % self.complete(i, True))
        if st in ("approved", "build_failed") and code:
            b.append("<details><summary>%s</summary>%s</details>" % ("Change the plan, or drop it" if st == "approved" else "Try again with a note, or drop it", self.decide(i, "Save notes" if st == "approved" else "Try again with these notes")))
        elif st in ("rejected", "expired", "parked", "killed"):
            b.append("<details><summary>Accept it after all</summary>%s</details>" % self.decide(i, "Accept after all"))
        b.append('<div class="acts talkto"><a class="btn" href="#chat">Talk it over</a></div>')
        more = ""
        if st in ("approved", "built", "build_failed") and code:
            who = engine.builder(self.s, i)
            more += '<div class="row"><div>%s %s</div>%s</div>' % (who, "builds this" if st == "approved" else "makes any further change", self.button("/idea/%d/builder" % i["id"], "Switch to " + other(who), to=other(who)))
        if i["reason"]:
            more += "<h3>Your notes</h3><pre>%s</pre>" % e(i["reason"])
        if i["found"] != "[]":
            more += "<h3>The reviewer's exact words</h3><ul>%s</ul>" % "".join("<li>%s</li>" % e(x) for x in json.loads(i["found"]))
        if st == "built":
            more += '<h3>The message to send</h3><pre id="handover">%s</pre>' % e(self.handover(i, p))
        if i["build_note"] and not done_before(i):
            more += "<h3>The builder's notes</h3><pre>%s</pre>" % e(i["build_note"])
        diff = read(github.folder(p, "diffs", "idea-%d.diff" % i["id"])) if i["branch"] else ""
        if diff:
            more += '<h3>Every changed line</h3><pre class="code" tabindex="0">%s</pre>' % e(diff[:200000])
        b.append(self.technical(i, more) + "</article>")
        return self.page(name, "/builds" if i["branch"] else "/ideas", "".join(b), idea=i)

    def handover(self, i, p):
        """All a developer, or Claude Code, needs to publish a build. The founder only passes it on."""
        repo, br = github.folder(p, "repo"), i["branch"]
        return ("Please publish a finished change in %s.\n\nWhat it does: %s.\n\nIt is on this Mac and not published. In your own copy of %s:\n1. Get it: git fetch %s %s:%s\n2. Look at it: git diff %s...%s\n"
                "3. If it is good, merge %s into %s, run the tests, and publish the way you always do.\nTell me before you publish if anything looks wrong.") % (p["name"], i["pitch"] or i["title"], p["name"], repo, br, br, p["branch"], br, br, p["branch"])

    def built(self, i, p):
        """A finished build: where it stands, what is left to fix, and how to take it. One thing to press."""
        here, left = "/idea/%d/" % i["id"], self.problems(i)
        told = self.told(i)
        b = ['<div class="verdict"><h2>%s</h2><p>%s</p></div>' % self.verdict(i)]
        if left:
            b.append(self.form(here + "fix", '<fieldset><legend>Tick what should be fixed%s</legend>%s</fieldset><div class="acts"><button class="main">Fix the ticked ones now</button></div>' % (
                ". I ticked what I would fix first" if any(x[3] == "fix" for x in left) else "", "".join(
                    '<label class="pick"><input type="checkbox" name="f%d" value="1"%s><span><b>%s</b>%s%s</span></label>' % (
                        n, " checked" if level == "fix" else "", e(title), ' <i class="tag %s">%s</i>' % (level, LEVELS[level]) if level in LEVELS else "", "<span>%s</span>" % e(when) if when else "") for n, title, when, level in left))))
        if told.get("try") and told.get("note") == i["build_note"]:
            b.append("<details><summary>How to see it working once it is live</summary><ol>%s</ol></details>" % "".join("<li>%s</li>" % e(x) for x in told["try"]))
        b.append('<details%s><summary>Put it live</summary><p>Nothing is live yet. CoFounder never publishes for you.</p><ol><li><b>Copy the message.</b> It says what to do, word for word.</li><li><b>Paste it</b> into Claude Code on this Mac, opened in your own copy of %s. The change is only on this Mac.</li><li><b>Press “It is live”</b> once it is out. CoFounder then checks if it helped.</li></ol><div class="acts"><button type="button" class="%s" data-copy="handover">Copy the message</button>%s</div></details>' % (
            "" if left else " open", e(p["name"]), "" if left else "main", self.button(here + "shipped", "It is live")))
        b.append("<details><summary>Drop it</summary>%s</details>" % self.form(here + "decide", '<label for="n">Why? CoFounder learns from this</label><textarea id="n" name="note" maxlength="4000" required></textarea><div class="acts"><button name="do" value="reject">Drop this build</button></div>'))
        return "".join(b)

    def health(self, p):
        s = self.s.snapshot(p["slug"])
        if not s:
            return "Not measured yet"
        m = s["metrics"]
        if "checks_failing" not in m:
            text = "Has no checks CoFounder can run"
        else:
            unknown = sum(str(v).startswith("unknown") for v in s["detail"].get("checks", {}).values()) if isinstance(s["detail"].get("checks"), dict) else 0
            text = "Checks pass" if not m["checks_failing"] else "%d check%s failing" % (m["checks_failing"], "" if m["checks_failing"] == 1 else "s")
            text += ", %d cannot run here" % unknown if unknown else ""
        return text + (", site is down" if m.get("site_up") == 0 else "")

    def projects(self):
        b = ["<h1>Projects</h1>", self.status()]
        for p in self.s.projects():
            on = "On" if p["enabled"] else "Off"
            b.append('<div class="row">%s<div class="grow"><h3><a href="/project/%s">%s</a></h3><span class="dim">%s · reviewed %s · %d commits in 60 days%s</span></div>%s</div>' % (
                harbour.icon(self.hue(p["slug"]), bool(p["reviewed"] and p["enabled"])), e(p["slug"]), e(p["name"]), e(self.health(p)), e(day(p["reviewed"])), p["commits"], " · private" if p["private"] else "",
                self.button("/project/%s/switch" % p["slug"], on)))
        wait = [p for p in self.s.projects() if not p["send_ok"]]
        if wait:
            b.append("<h2 id=\"private\">Private code</h2><p>Reviews send code to Antigravity (Google). Builds and conversations send it to Claude (Anthropic) when you chose Claude for them. Secrets, databases, data files and contact details are taken out first. These private projects wait for your OK:</p>")
            b += ['<div class="row"><div>%s<br><span class="dim">%s</span></div>%s</div>' % (e(p["name"]), e(p["repo"]), self.button("/project/%s/send" % p["slug"], "Allow", ok=1)) for p in wait]
        return self.page("Projects", "/projects", "".join(b))

    def project(self, p):
        slug, s = p["slug"], self.s
        cur, old = s.snapshot(slug), s.snapshot(slug, 7)
        b = ['<div class="water">%s</div>' % harbour.strip(self.hue(slug), now().hour, bool(p["reviewed"])), "<h1>%s</h1>" % e(p["name"]), '<p class="dim">%s · %s · reviewed %s</p>' % (e(p["repo"]), "private" if p["private"] else "public", e(day(p["reviewed"]))),
             '<div class="acts">%s%s%s</div>' % (self.button("/project/%s/switch" % slug, "Turn off" if p["enabled"] else "Turn on"),
                                                self.button("/project/%s/review" % slug, "Review now") if p["send_ok"] else self.button("/project/%s/send" % slug, "Allow code to go to Antigravity", ok=1),
                                                self.button("/project/%s/send" % slug, "Stop sending code", ok=0) if p["send_ok"] and p["private"] else "")]
        if not p["enabled"]:
            b.append("<p>Off: it is not reviewed.</p>")
        b.append("<h2>Health</h2>")
        if cur:
            b.append('<p class="dim">Measured %s</p><table>' % e(day(cur["day"])))
            for k, v in cur["metrics"].items():
                was = old["metrics"].get(k) if old else None
                change = "" if was is None or was == v else "%+g in a week" % round(v - was, 2)
                b.append('<tr><td>%s</td><td class="n">%s<br><span class="dim">%s</span></td></tr>' % (e(sense.meaning(p, k)), number(v), change))
            b.append("</table>")
            ch = cur["detail"].get("checks")
            if isinstance(ch, dict) and ch:
                b.append("<details><summary>For your developer: its own checks</summary>%s</details>" % "".join("<p><b>%s</b></p><pre>%s</pre>" % (e(k), e(v)) for k, v in ch.items()))
            if cur["detail"].get("sensor_errors"):
                b.append('<div class="warn">Could not be measured: %s</div>' % e("; ".join(cur["detail"]["sensor_errors"])))
        else:
            b.append("<p>Not measured yet.</p>")
        rev = s.rows("SELECT * FROM reviews WHERE project=? ORDER BY id DESC LIMIT 20", slug)
        ideas = s.ideas(project=slug)
        b.append("<h2>History</h2>")
        for r in rev:
            state = {"done": "Reviewed", "failed": "Review failed", "open": "Review under way, %d of %d steps done" % (len(json.loads(r["done"])), len(engine.STEPS))}[r["status"]]
            b.append('<div class="row"><div>%s %s<br><span class="dim">%s</span></div></div>' % (state, e(day(r["finished"] or r["started"])), e(r["error"] or r["note"])))
        b += ['<div class="row"><div>%s<span class="dim">%s%s</span></div></div>' % (self.head(i), STATUS[i["status"]], ": " + e(i["outcome"]) if i["outcome"] else "") for i in sorted(ideas, key=lambda i: -i["id"])[:40]]
        if not rev and not ideas:
            b.append("<p>Nothing yet.</p>")
        b.append("<h2>Your rules</h2>" + self.form("/project/%s/save" % slug,
                 '<label for="r">Every agent reads these before working on %s</label><textarea id="r" name="rules" rows="8" maxlength="20000">%s</textarea>'
                 '<label for="s">Public address, if it has one (it is timed at each review)</label><input id="s" type="text" name="site" value="%s" placeholder="https://" maxlength="200">'
                 '<div class="acts"><button class="main">Save</button></div>' % (e(p["name"]), e(read(github.folder(p, "founder.md"))), e(p["site"]))))
        for title, f in (("For your developer: what CoFounder knows about it", "brain.md"), ("Lessons from your decisions", "lessons.md")):
            if read(github.folder(p, f)):
                b.append("<details><summary>%s</summary><pre>%s</pre></details>" % (title, e(read(github.folder(p, f)))))
        held = json.loads(p["withheld"] or "[]")
        if held:
            b.append("<details><summary>For your developer: files no model may see (%d)</summary><pre>%s</pre></details>" % (len(held), e("\n".join(held))))
        return self.page(p["name"], "/projects", "".join(b))

    def builds(self):
        s, b = self.s, ["<h1>Builds and results</h1>"]
        used = engine.Engine.builds_today(self)
        b.append('<p class="dim">%d of %d builds used today. <a href="/settings">Change the limit</a>. Complete now is never held back by it.</p>' % (used, setting(s, "builds_per_day")) + self.switch())
        now_ = engine.build_queue(s)
        places = {i["id"]: self.where(i, n) for n, i in enumerate(now_)}
        for title, rows, none in (("To build", now_, ""), ("Ready for you to review", s.ideas("built"), "No builds are ready."), ("Could not be built", s.ideas("build_failed"), ""),
                                  ("Shipped, being measured", s.ideas("shipped"), ""), ("Results", s.ideas("measured"), "No results yet. Shipped ideas are measured after 14 days.")):
            if rows or none:
                b.append("<h2>%s</h2>" % title)
            for i in rows:
                extra = i["outcome"] or ("live since %s" % day(i["shipped"]) if i["shipped"] else places.get(i["id"], ""))
                mood = "good" if extra.startswith("better") else "bad" if extra.startswith("worse") else "dim"
                b.append('<div class="row"><div>%s<span class="%s">%s</span></div>%s</div>' % (self.head(i), mood, e(extra), self.complete(i)))
            if not rows and none:
                b.append("<p>%s</p>" % none)
        return self.page("Builds", "/builds", "".join(b))

    def report(self):
        s, b = self.s, ["<h1>Weekly report</h1>"]
        ok = s.get("updesk_ok")
        project = setting(s, "updesk_project") or "no project"
        b.append("<p>One UpDesk task a week, every %s, assigned to you, in <b>%s</b>. %s</p>" % (e(setting(s, "report_day")), e(project), "Posting is on." if ok else "Posting is off until you allow it. A task cannot be deleted from here."))
        b.append('<div class="acts">%s</div>' % (self.button("/report/allow", "Stop posting", ok=0) if ok else self.button("/report/allow", "Allow weekly posting", True, ok=1)))
        if not s.get("updesk_connected"):
            b.append('<div class="warn">UpDesk is not connected. Once UpDesk accepts CoFounder, run <b>cofounder updesk-login</b> in Terminal.</div>')
        for r in s.rows("SELECT * FROM reports ORDER BY id DESC LIMIT 20"):
            state = {"draft": "Not posted", "sending": "Being posted", "sent": "Posted"}[r["status"]]
            b.append('<h2>%s</h2><p class="dim">%s%s%s</p><div class="box"><pre>%s</pre></div>' % (e(r["title"]), state, ": " + e(r["error"]) if r["error"] else "",
                     ' · <a href="%s" rel="noreferrer">Open in UpDesk</a>' % e(r["url"]) if r["url"].startswith("https://") else "", e(r["body"])))
        if not s.one("SELECT 1 FROM reports"):
            b.append("<p>No report yet. The first one is written on the report day after a review.</p>")
        return self.page("Report", "/report", "".join(b))

    def agents(self):
        b = ["<h1>Your team</h1><p>They think, draft and build. Nothing is accepted, changed or published without you.</p><div class=\"crew\">"]
        for a, (who, what) in engine.AGENTS.items():
            model = setting(self.s, model_key(self.s, a))
            who = "Claude" if is_claude(model) else "Antigravity"
            pick = self.form("/agent/%s/model" % a, '<label for="m-%s">Model%s</label><div class="model">%s<button>Use</button></div>' % (
                a, {"retro": ", shared with the Librarian", "shared": ", shared with the Coach"}.get(a, ""), self.pick("m-" + a, "model", "either" if a in ("build", "talk", "desk") else "model", model)))
            b.append('<div class="box" id="%s"><div class="who"><span class="face c%d">%s</span><h3>%s</h3></div><p>%s</p><div class="dim">%s</div>%s<details%s><summary>Your remarks</summary>%s</details><details><summary>Instructions</summary><pre>%s</pre></details></div>' % (
                a, HUE[a], harbour.glyph(a), TEAM[a], e(what), who, pick, " open" if self.s.remark(a) else "",
                self.form("/agent/%s" % a, '<label for="r-%s">Added to its instructions from the next run</label><textarea id="r-%s" name="text" maxlength="8000">%s</textarea><div class="acts"><button>Save remarks</button></div>' % (a, a, e(self.s.remark(a)))), e(agy.template(a))))
        b.append("</div>" + self.tell() + "<h2>What you told all of them</h2>" + self.form("/tell", '<label for="all">Every agent reads this first</label><textarea id="all" name="all" maxlength="20000">%s</textarea><div class="acts"><button>Save</button></div>' % e(read(path("notes.md")))))
        b.append("<details><summary>What every agent is told first</summary><pre>%s</pre></details>" % e(agy.template("common")))
        if read(path("shared.md")):
            b.append("<details><summary>Lessons that hold for all projects</summary><pre>%s</pre></details>" % e(read(path("shared.md"))))
        return self.page("Team", "/agents", "".join(b), wide=True)

    def log(self):
        s = self.s
        b = ["<h1>Log</h1><h2>Last 7 days</h2><table>"]
        for who, eng in (("Antigravity", "agy"), ("Claude", "claude")):
            u = s.usage(eng)
            b.append('<tr><td>%s</td><td class="n">%s tokens<br><span class="dim">%d jobs, %d failed</span></td></tr>' % (who, number(u["t"]), u["n"], u["bad"]))
        q = s.get("quota")
        b.append('<tr><td>Antigravity weekly quota left</td><td class="n">%s<br><span class="dim">%s</span></td></tr></table>' % (q + "%" if q else "unknown", "read " + day(s.get("quota_at")) if s.get("quota_at") else ""))
        b.append('<h2>Jobs</h2><div class="wide"><table>')
        for r in s.rows("SELECT * FROM runs ORDER BY id DESC LIMIT 200"):
            who = {"agy": "Antigravity", "claude": "Claude", "code": "Code"}[r["engine"]]
            b.append('<tr><td class="t">%s<br><span class="dim">%s</span></td><td>%s%s<br><span class="%s">%s</span></td><td class="n">%s<br><span class="dim">%ds</span></td></tr>' % (
                e(day(r["at"])), e(r["at"][11:16]), e(" · ".join(x for x in (who, self.names.get(r["project"], ""), r["job"]) if x)),
                e(" · " + r["division"]) if r["division"] else "", "dim" if r["ok"] else "bad", e(r["model"] if r["ok"] else "Failed: " + (r["error"] or "no reason given")),
                number(r["tokens"]) if r["tokens"] else "", r["secs"]))
        return self.page("Log", "/log", "".join(b) + "</table></div>")

    def switch(self):
        who = engine.builder(self.s)
        return '<div class="row"><div>%s builds, unless an idea says otherwise</div>%s</div>' % (who, self.button("/builder", "Switch to " + other(who), to=other(who)))

    def quota(self):
        """Every limit of both engines, from the last reading."""
        b = []
        for who, key, at, keep in (("Antigravity", "agy", "quota_at", "agy_min_quota"), ("Claude", "claude", "quota_at:claude", "claude_min_quota")):
            when = self.s.get(at)
            b.append("<h3>%s</h3>" % who)
            for name, left, again in json.loads(self.s.get("limits:" + key) or "[]"):
                b.append('<div class="top"><span>%s</span><b>%d%% left</b></div><progress max="100" value="%d" aria-label="%s, %s"></progress>' % (e(name + (", starts again " + again if again else "")), left, left, who, e(name)))
            b.append('<p class="dim">%s CoFounder stops using it below %d%% of the week.</p>' % ("Read %s at %s." % (e(day(when)), e(when[11:16])) if when and self.s.get("limits:" + key) else "Not read yet. This takes a few seconds.", setting(self.s, keep)))
        return "".join(b)

    def pick(self, ident, name, kind, now_on):
        """A list of the models this job may use. One that is no longer offered stays listed while it is in use."""
        groups = [] if kind == "claude" else [["Antigravity", json.loads(self.s.get("models:agy") or "[]") or AGY_MODELS]]
        groups += [] if kind == "model" else [["Claude", CLAUDE_MODELS]]
        if now_on not in [m for _, ms in groups for m, _ in ms]:
            groups.insert(0, ["In use now", [[now_on, now_on]]])
        return '<select id="%s" name="%s">%s</select>' % (ident, name, "".join('<optgroup label="%s">%s</optgroup>' % (g, "".join(
            '<option value="%s"%s>%s</option>' % (e(m), " selected" if m == now_on else "", e(label)) for m, label in ms)) for g, ms in groups))

    def save_settings(self, new):
        both = dict({k: setting(self.s, k) for k in SETTINGS}, **new)
        if both["model_scan"] == both["model_critic"]:
            raise Problem("The model that challenges ideas must differ from the one that finds them.")
        if both["model_build_agy"] == both["model_review"]:
            raise Problem("The Antigravity model that builds must differ from the one that reviews.")
        for k, v in new.items():
            self.s.set("set:" + k, v)

    def settings(self, error=""):
        f = []
        for k, (default, kind, low, high, label) in SETTINGS.items():
            v = setting(self.s, k)
            if kind == "day":
                box = '<select id="%s" name="%s">%s</select>' % (k, k, "".join("<option%s>%s</option>" % (" selected" if d == v else "", d) for d in DAYS))
            elif kind == "yesno":
                box = '<select id="%s" name="%s">%s</select>' % (k, k, "".join("<option%s>%s</option>" % (" selected" if d == v else "", d) for d in ("Yes", "No")))
            elif kind == "builder":
                box = '<select id="%s" name="%s">%s</select>' % (k, k, "".join("<option%s>%s</option>" % (" selected" if d == v else "", d) for d in BUILDERS))
            elif kind in ("model", "claude", "either"):
                box = self.pick(k, k, kind, v)
            elif kind == "int":
                box = '<input id="%s" type="number" name="%s" value="%s" min="%s" max="%s" required>' % (k, k, e(v), low, high)
            else:
                box = '<input id="%s" type="text" name="%s" value="%s" autocapitalize="off" spellcheck="false">' % (k, k, e(v))
            f.append('<label for="%s">%s</label>%s' % (k, e(label), box))
        paused = self.s.get("paused")
        refresh(self.s)
        return self.page("Settings", "/settings", "<h1>Settings</h1><h2>What is left</h2><div id=\"quota\">" + self.quota() + "</div>%s<h2>Choices</h2>%s<h2>Background work</h2><p>%s</p><div class=\"acts\">%s</div>" % (
            '<div class="warn">%s</div>' % e(error) if error else "", self.form("/settings", "".join(f) + '<div class="acts"><button class="main">Save</button></div>'),
            "Paused." if paused else "On.", self.button("/pause", "Resume" if paused else "Pause", on=0 if paused else 1)))

    def get(self, u, q=None):
        q = q or {}
        if u in ("/", "/decide"):
            if self.s.get("news"):
                self.s.set("news", "")
            return self.home() if u == "/" else self.decide_page(int(q["did"]) if re.match(r"^\d{1,9}$", q.get("did", "")) else 0)
        m = re.match(r"^/chat/(\d{1,9})$", u)
        if m and (m.group(1) == "0" or self.s.idea(int(m.group(1)))):
            return self.messages(self.s.idea(int(m.group(1))))
        fixed = {"/ideas": self.ideas, "/mine": self.mine, "/more": self.more, "/projects": self.projects, "/builds": self.builds, "/report": self.report, "/agents": self.agents, "/log": self.log, "/settings": self.settings}
        if u in fixed:
            return fixed[u]()
        m = re.match(r"^/idea/(\d{1,9})$", u)
        if m and self.s.idea(int(m.group(1))):
            return self.idea(self.s.idea(int(m.group(1))))
        m = re.match(r"^/project/([a-z0-9-]+)$", u)
        if m and self.s.project(m.group(1)):
            return self.project(self.s.project(m.group(1)))
        raise NotFound()

    # --- changes. Each returns the page to show next.
    def post(self, u, f):
        s = self.s
        m = re.match(r"^/idea/(\d{1,9})/(decide|tick|shipped|build|builder|go|wait|complete|fix|later|undo|say|offer|warm|read|stop)$", u)
        if m:
            i = s.idea(int(m.group(1)))
            if not i:
                raise NotFound()
            return self.change_idea(i, m.group(2), f)
        m = re.match(r"^/project/([a-z0-9-]+)/(switch|send|save|review)$", u)
        if m:
            p = s.project(m.group(1))
            if not p:
                raise NotFound()
            there = self.change_project(p, m.group(2), f)
            return "/" if f.get("back") == "home" else there
        m = re.match(r"^/agent/(\w+)$", u)
        if m and m.group(1) in engine.AGENTS:
            s.write("INSERT INTO remarks VALUES(?,?) ON CONFLICT(agent) DO UPDATE SET text=excluded.text", m.group(1), f.get("text", "").strip()[:8000])
            return "/agents"
        m = re.match(r"^/agent/(\w+)/model$", u)
        if m and m.group(1) in engine.AGENTS:
            a, model = m.group(1), f.get("model", "")
            if a == "build":  # choosing a model also chooses who builds
                new = {"builder": "Claude" if is_claude(model) else "Antigravity", "model_build" if is_claude(model) else "model_build_agy": model}
            else:
                new = {model_key(s, a): model}
            self.save_settings({k: check_setting(k, v) for k, v in new.items()})
            if re.match(r"^/(idea/\d{1,9})?$", f.get("back", "")):
                return f["back"]
            return "/agents#" + a
        m = re.match(r"^/desk/(say|offer|warm|read|stop)$", u)
        if m:
            return self.converse(0, m.group(1), f, "/")
        if u == "/mine/add":
            if f.get("about") and not s.project(f["about"]):
                raise Problem("That project is not here any more.")
            if not plain_lines(f.get("text", "")):
                raise Problem("Write what you need to do first.")
            s.add_todos(f["text"][:4000], f.get("about", ""))
            return "/mine"
        m = re.match(r"^/mine/(\d{1,9})/(done|undo)$", u)
        if m:
            s.write("UPDATE todos SET done=? WHERE id=?", now().isoformat() if m.group(2) == "done" else "", int(m.group(1)))
            return "/mine"
        if u == "/complete-all":
            for i in engine.build_queue(s):
                if self.complete(i):
                    engine.rush(s, i["id"])
            start("rush")
            return "/"
        if u == "/stop":
            s.set("stop", "1")
            return "/"
        if u == "/tell":
            clean = lambda t: t.replace("\r\n", "\n").strip()
            if "all" in f:
                save(path("notes.md"), clean(f["all"])[:20000])
                return "/agents"
            text, p = clean(f.get("text", ""))[:2000], s.project(f.get("about", ""))
            if not text:
                raise Problem("Write your remark first.")
            if f.get("about") and not p:
                raise Problem("That project is not here any more.")
            self.remember(p, text)
            return "/agents"
        if u == "/builder":
            s.set("set:builder", check_setting("builder", f.get("to", "")))
            return "/" if f.get("back") == "home" else "/builds"
        if u == "/settings":
            new = {k: check_setting(k, f[k]) for k in SETTINGS if k in f}
            self.save_settings(new)
            return "/settings"
        if u == "/pause":
            s.set("paused", "1" if f.get("on") == "1" else "")
            return "/settings"
        if u == "/report/allow":
            if f.get("ok") == "1" and not setting(s, "updesk_project"):
                raise Problem("Choose the UpDesk project in Settings first.")
            s.set("updesk_ok", "1" if f.get("ok") == "1" else "")
            return "/report"
        raise NotFound()

    def change_idea(self, i, what, f):
        s, here = self.s, "/idea/%d" % i["id"]
        if what == "decide":
            note = f.get("note", "").strip()[:4000]
            quick = re.match(r"^no([0-9])$", f.get("do", ""))
            if quick and int(quick.group(1)) < len(REASONS):
                f, note = dict(f, do="reject"), REASONS[int(quick.group(1))] + (": " + note if note else "")
            if f.get("do") == "later":
                return self.put_off(i, note)
            if f.get("do") == "reject":
                if not note:
                    raise Problem("Say why in a few words. That reason is what CoFounder learns from.")
                ok = s.move(i["id"], ("proposed", "approved", "built", "build_failed"), status="rejected", reason=note, decided=now().isoformat(), build="")
            elif f.get("do") in ("accept", "now"):
                steps = i["steps"]
                if i["kind"] == "people" and json.loads(steps) == []:
                    steps = json.dumps([{"text": x.strip(), "done": False} for x in re.split(r"(?<=[.;])\s+|\n+", i["sharper"] or i["proposal"]) if x.strip()][:10])
                ok = s.move(i["id"], ("proposed", "approved", "rejected", "expired", "parked", "killed", "build_failed"), status="approved", reason=note, decided=now().isoformat(), steps=steps)
            else:
                raise Problem("Choose Accept or Reject.")
            if not ok:
                raise Problem("This idea has moved on: it is now “%s”." % STATUS[s.idea(i["id"])["status"]].lower())
            if f.get("do") == "now" and i["kind"] == "code":
                engine.rush(s, i["id"])
                start("rush")
                return "/"
            return "/decide?did=%d" % i["id"] if i["status"] == "proposed" else here
        if what in ("say", "offer", "warm", "read", "stop"):
            return self.converse(i["id"], what, f, here)
        if what == "later":
            return self.put_off(i)
        if what == "undo":
            if i["later"] > now().date().isoformat():
                s.update(i["id"], later="")
            elif i["branch"] or i["build"] or i["decided"][:10] != now().date().isoformat() or not s.move(i["id"], ("approved", "rejected"), status="proposed", decided="", reason=i["reason"] if i["status"] == "approved" else ""):
                raise Problem("This can no longer be undone here. Open the idea to change it.")
            return "/decide"
        if what == "tick":
            steps, n = json.loads(i["steps"]), f.get("n", "")
            if i["status"] != "approved" or not n.isdigit() or int(n) >= len(steps):
                raise Problem("That checklist item is gone.")
            steps[int(n)]["done"] = not steps[int(n)]["done"]
            s.update(i["id"], steps=json.dumps(steps))
            return {"today": "/decide", "mine": "/mine"}.get(f.get("back"), here)
        if what == "shipped":
            if i["status"] not in ("approved", "built", "build_failed"):
                raise Problem("Only an accepted idea can be marked as live.")
            engine.Engine(s).ship(i)
            return here
        if what == "complete":
            return self.finish(i)
        if what in ("go", "wait"):
            there, held = "/" if f.get("back") == "home" else here, engine.stuck(s, i)
            if i["status"] != "approved" or i["kind"] != "code" or self.building(i):
                raise Problem("This one is already on its way, or has moved on.")
            if what == "wait":
                s.set("resume:%d" % i["id"], (held[1] if held else now().isoformat()) if f.get("on") == "1" else "")
                return there
            if f.get("model") not in [m for m, _ in engine.ways_on(s, i)]:
                raise Problem("That model cannot take over right now.")
            engine.switch(s, i, f["model"])
            engine.rush(s, i["id"])
            start("rush")
            return there
        if what == "builder":
            s.set("model:%d" % i["id"], "")
            s.set("builder:%d" % i["id"], check_setting("builder", f.get("to", "")))
            return "/" if f.get("back") == "home" else here
        if what == "fix":
            chosen = [n for n in range(len(json.loads(i["found"]))) if f.get("f%d" % n)]
            if i["status"] != "built":
                raise Problem("There is no finished build to fix.")
            if not chosen:
                raise Problem("Tick at least one problem to fix.")
            if not engine.Engine(s).fix(i, chosen):
                raise Problem("This idea has moved on.")
            engine.rush(s, i["id"])
            start("rush")
            return here
        if i["status"] != "approved" or i["kind"] != "code":
            raise Problem("Only an accepted code idea can be built.")
        engine.rush(s, i["id"])
        start("rush")
        return "/" if f.get("back") == "home" else "/builds"

    def remember(self, p, text):
        where = github.folder(p, "founder.md") if p else path("notes.md")
        save(where, (read(where).rstrip() + "\n- %s (%s)\n" % (text.replace("\n", "\n  "), day(now().isoformat()))).lstrip())

    def converse(self, key, what, f, here):
        if what == "offer":
            return self.take_offer(key, f.get("m", ""), here)
        if what in ("warm", "read"):
            live.HUB.warm(key, what == "read")
        elif what == "stop":
            live.HUB.stop(key)
        else:
            text = (f.get("quick") or f.get("text", "")).replace("\r\n", "\n").strip()[:4000]
            if not text:
                raise Problem("Write your message first.")
            if not live.HUB.say(key, text, self.s):
                raise Problem("CoFounder is still answering your last message.")
        return here

    def take_offer(self, key, n, here):
        """The button under the last answer. What it does is read from the saved message, never from the form."""
        said, i = self.s.talk(key), self.s.idea(key) if key else None
        can, m = engine.offers(i) if i else engine.desk_offers(self.s), said[-1] if said else None
        if not m or str(m["id"]) != n or m["used"] or m["offer"] not in can or live.HUB.busy(key):
            raise Problem("This button is out of date. Ask again.")
        do, _, target = m["offer"].partition(" ")
        note, there, new = m["note"], here, ""
        i = self.s.idea(int(target)) if target.isdigit() else i
        if do == "remember":
            self.remember(self.s.project(i["project"]) if i else None, note)
        elif do == "todo":
            self.s.add_todos(note, i["project"] if i else "")
            new = "/mine"
        elif do == "done":
            self.post("/mine/%s/done" % target, {})
            new = "/mine"
        elif do == "add":
            n = engine.add_task(self.s, target or i["project"], note)
            if not n:
                raise Problem("There is already a task like this one in that project.")
            new = there = "/idea/%d" % n
        elif do == "change":
            self.rewrite(i, note)
        elif do == "review":
            start("review", target)
        elif do == "build":
            self.change_idea(i, "build", {})
        elif do == "fix":
            found = json.loads(i["found"]) + ["The founder asks: " + note]
            self.s.update(i["id"], found=json.dumps(found))
            if not engine.Engine(self.s).fix(self.s.idea(i["id"]), [len(found) - 1]):
                raise Problem("This idea has moved on.")
            there = "/builds"
        elif do == "later":
            there = self.put_off(i)
        else:
            if do == "accept" and i["status"] in ("proposed", "approved") and i["reason"] and i["reason"] not in note:
                note = i["reason"] + "\n" + note  # what you wrote earlier still counts
            there = self.change_idea(i, "decide", {"do": do, "note": note})
        self.s.write("UPDATE talk SET used=? WHERE id=?", can[m["offer"]][0], m["id"])
        return new or (there if key else "/")

    def rewrite(self, i, note):
        """Changes what a task says, and leaves your decision about it as it was."""
        f = {"reason": note}
        if i["kind"] == "people":
            done = {x["text"] for x in json.loads(i["steps"]) if x["done"]}
            steps = plain_lines(note)[:10]
            f = {"steps": json.dumps([{"text": x, "done": x in done} for x in steps])}
        if self.building(i) or i["build"] or not self.s.move(i["id"], ("proposed", "approved"), **f):
            raise Problem("This one is already being built. Wait for it, then ask for the change.")

    def put_off(self, i, note=None):
        f = {"later": (now().date() + datetime.timedelta(days=1)).isoformat()}
        if note is not None:
            f["reason"] = note
        if not self.s.move(i["id"], ("proposed", "built"), **f):
            raise Problem("This idea has moved on.")
        return "/decide?did=%d" % i["id"]

    @property
    def store(self):  # lets Engine.builds_today read through this object
        return self.s

    def change_project(self, p, what, f):
        s, here = self.s, "/project/" + p["slug"]
        if what == "switch":
            s.set_project(p["slug"], enabled=0 if p["enabled"] else 1)
            return "/projects"
        if what == "send":
            s.set_project(p["slug"], send_ok=1 if f.get("ok") == "1" else 0)
            return "/projects"
        if what == "save":
            site = f.get("site", "").strip().rstrip("/")
            if site and not re.match(r"^https?://[A-Za-z0-9.\-]+(:\d+)?$", site):
                raise Problem("The public address should look like https://example.com, without a path.")
            s.set_project(p["slug"], site=site)
            save(github.folder(p, "founder.md"), f.get("rules", "").replace("\r\n", "\n")[:20000])
            return here
        if not p["send_ok"]:
            raise Problem("Allow this project's code to go to Antigravity first.")
        start("review", p["slug"])
        return here


def mac(s, _last={}):
    """Why background work waits. Asking macOS takes a moment, so the answer is kept for a few seconds."""
    if time.time() - _last.get("at", 0) > 4:
        _last.update(at=time.time(), why=engine.why_wait(s))
    return "Paused" if s.get("paused") else _last["why"]


def start(*args):
    """Runs a job you asked for right away, apart from the dashboard."""
    with open(path("logs", "worker.log"), "a") as log:
        subprocess.Popen([sys.executable, os.path.join(APP, "cofounder.py")] + list(args), stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)


class Handler(http.server.BaseHTTPRequestHandler):
    server_version, sys_version, timeout = "CoFounder", "", 20

    def answer(self, status, body, kind="text/html; charset=utf-8", **headers):
        data = body.encode("utf-8")
        self.send_response(status)
        for k, v in dict({"Content-Type": kind, "Content-Length": len(data), "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
                          "Referrer-Policy": "same-origin", "Cross-Origin-Resource-Policy": "same-origin", "Cross-Origin-Opener-Policy": "same-origin",
                          "Content-Security-Policy": "default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"}, **headers).items():
            self.send_header(k, str(v))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def foreign(self):
        """True for anything that did not come from the dashboard itself or from the address bar."""
        if self.headers.get("Host", "") not in HOSTS:
            return True  # another name pointing at this Mac (DNS rebinding)
        if self.command == "POST":
            origin = self.headers.get("Origin")
            return origin not in ["http://" + h for h in HOSTS] or self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin"
        # A link from UpDesk may open a page; another site may not embed or read one.
        return self.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site") and self.headers.get("Sec-Fetch-Mode") != "navigate"

    def do_GET(self):
        self.serve(None)

    do_HEAD = do_GET

    def do_POST(self):
        size = self.headers.get("Content-Length", "")
        if not size.isdigit() or int(size) > 200_000 or self.headers.get_content_type() != "application/x-www-form-urlencoded":
            self.close_connection = True
            return self.answer(400, "Bad request", "text/plain")
        body = self.rfile.read(int(size)).decode("utf-8", "replace")
        self.serve(dict(urllib.parse.parse_qsl(body, keep_blank_values=True, max_num_fields=60)))

    def serve(self, form):
        if self.foreign():
            return self.answer(403, "This page answers only to itself.", "text/plain")
        u = urllib.parse.urlsplit(self.path).path
        if u == "/style.css":
            return self.answer(200, read(os.path.join(APP, "style.css")), "text/css")
        if u == "/app.js":
            return self.answer(200, read(os.path.join(APP, "app.js")), "text/javascript; charset=utf-8")
        if u == "/enter" and form is None:
            given = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query)).get("t", "")
            if same(given, read(path("ticket"))):
                os.remove(path("ticket"))
                return self.answer(303, "", Location="/", **{"Set-Cookie": "cofounder=%s; HttpOnly; SameSite=Lax; Path=/; Max-Age=34560000" % pass_()})
        cookies = dict(c.strip().split("=", 1) for c in self.headers.get("Cookie", "").split(";") if "=" in c)
        if not same(cookies.get("cofounder", ""), pass_()):
            return self.answer(401, '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>CoFounder</title>'
                               '<link rel="stylesheet" href="/style.css"><main><h1>Open CoFounder from its icon once</h1><p>Open the CoFounder app on your Mac, or run this in Terminal. It signs this browser in and keeps it signed in:</p>'
                               '<pre class="code">cofounder</pre></main></html>')
        if u == "/live" and form is None:
            return self.stream()
        s = Store(path("state.db"))
        try:
            pages = Pages(s)
            try:
                if form is None:
                    return self.answer(200, pages.get(u, dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))))
                if not same(form.get("key", ""), token()):
                    return self.answer(403, "This form has expired. Go back, reload the page and try again.", "text/plain; charset=utf-8")
                return self.answer(303, "", Location=pages.post(u, form))
            except (Problem, ValueError) as x:
                if u == "/settings":
                    return self.answer(400, pages.settings(str(x)))
                return self.answer(400, pages.page("Not saved", "", '<h1>Not saved</h1><p>%s</p><p>Use your browser\'s Back button; your text is still there.</p>' % e(x)))
            except NotFound:
                return self.answer(404, pages.page("Not found", "", "<h1>Not found</h1><p>There is nothing at this address.</p>"))
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as x:
            print(now().isoformat(), "page error", u, repr(x), file=sys.stderr, flush=True)
            self.answer(500, "Something went wrong. Details are in %s" % path("logs", "dashboard.log"), "text/plain; charset=utf-8")
        finally:
            s.close()

    def stream(self):
        """Sends what changed, for as long as the page is open."""
        self.send_response(200)
        for k, v in (("Content-Type", "text/event-stream"), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("Cross-Origin-Resource-Policy", "same-origin")):
            self.send_header(k, v)
        self.end_headers()
        s, seen, sent, db, drawn, beat = Store(path("state.db")), -1, {}, None, 0, 0
        try:
            while True:
                out, mark = {}, s.one("PRAGMA data_version")["data_version"]
                if mark != db or time.time() - drawn > 5:  # somebody wrote something, or the Mac's own state may have changed
                    db, drawn = mark, time.time()
                    out["parts"] = {k: v for k, v in Pages(s).parts().items() if sent.get(k) != v}
                    sent.update(out["parts"])
                turns = {str(k): {"busy": t["busy"], "steps": plain_steps(t["steps"])[-5:], "text": t["text"]} for k, t in list(live.HUB.turns.items()) if t["busy"] or "turn%d" % k in sent}
                out["turns"] = {k: t for k, t in turns.items() if sent.get("turn" + k) != t}
                sent.update({"turn" + k: json.loads(json.dumps(t)) for k, t in out["turns"].items()})
                if out.get("parts") or out["turns"]:
                    self.wfile.write(("data: %s\n\n" % json.dumps(out)).encode())
                elif time.time() - beat > 15:
                    self.wfile.write(b": still here\n\n")
                else:
                    seen = live.HUB.wait(seen, 0.3)
                    continue
                beat = time.time()
        except (OSError, ValueError):
            pass  # the page was closed
        finally:
            s.close()

    def log_message(self, *a):
        pass


def serve():
    os.makedirs(path("logs"), exist_ok=True)
    Store(path("state.db")).close()
    token()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    srv.daemon_threads = True
    threading.Thread(target=live.HUB.tidy, daemon=True).start()
    signal.signal(signal.SIGTERM, lambda *a: (live.HUB.close_all(), os._exit(0)))
    print(now().isoformat(), "dashboard on http://127.0.0.1:%d" % PORT, flush=True)
    srv.serve_forever()
