"""The dashboard. Plain pages and forms with no scripts, served to this Mac only."""
import datetime
import hmac
import html as H
import http.server
import json
import os
import re
import secrets
import subprocess
import sys
import urllib.parse

import agy
import engine
import github
import sense
from conf import APP, DAYS, PORT, SETTINGS, check_setting, now, path, read, save, setting
from store import Store

e = lambda s: H.escape(str(s))  # everything shown may have come from a model or the web
HOSTS = {"127.0.0.1:%d" % PORT, "localhost:%d" % PORT}
STATUS = {"new": "Not judged yet", "parked": "Good, but not among the best", "killed": "Killed by the critic", "proposed": "Waiting for you",
          "approved": "Accepted", "rejected": "Rejected", "expired": "Expired", "built": "Built, ready to review", "build_failed": "Build failed",
          "shipped": "Shipped, being measured", "measured": "Measured"}

CSS = """
:root{--bg:#f6f5f1;--card:#fff;--soft:#eeece6;--ink:#1b1b19;--dim:#62615a;--line:#dcdad2;--act:#0f5c4a;--on:#fff;--good:#0f5c4a;--bad:#a3341d}
@media(prefers-color-scheme:dark){:root{--bg:#131412;--card:#1c1e1b;--soft:#272925;--ink:#efeee9;--dim:#a5a49b;--line:#363832;--act:#7fd6b8;--on:#0b2a21;--good:#7fd6b8;--bad:#ff9d88}}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}@view-transition{navigation:auto}
body{margin:0;background:var(--bg);color:var(--ink);font:17px/1.5 system-ui,sans-serif;overflow-wrap:anywhere}
a{color:var(--act)}nav{border-bottom:1px solid var(--line)}nav div{max-width:720px;margin:auto;display:flex;flex-wrap:wrap;padding:0 8px}
nav a{padding:14px 10px;color:var(--dim);text-decoration:none;white-space:nowrap;font-size:16px}nav a[aria-current]{color:var(--ink);font-weight:600;box-shadow:inset 0 -2px var(--act)}
nav b{font-weight:600;color:var(--act)}
main{max-width:720px;margin:auto;padding:24px 16px 72px}h1{font-size:26px;line-height:1.25;margin:4px 0 8px}h2{font-size:19px;margin:40px 0 8px}h3{font-size:17px;line-height:1.35;margin:2px 0 6px}
p{margin:8px 0}.dim{color:var(--dim);font-size:15px}.good{color:var(--good)}.bad{color:var(--bad)}
.box,.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;margin:0 0 16px}.warn{background:var(--card);border:1px solid var(--bad);border-radius:12px;padding:12px 16px;margin:12px 0}
.row{border-top:1px solid var(--line);padding:12px 0;display:flex;gap:12px;justify-content:space-between;align-items:center}.row>div{min-width:0}.row:last-of-type{border-bottom:1px solid var(--line)}
label{display:block;font-size:15px;color:var(--dim);margin:12px 0 4px}textarea,input[type=text],input[type=number],select{width:100%;font:inherit;color:var(--ink);background:var(--card);border:1px solid var(--dim);border-radius:8px;padding:10px}
textarea{min-height:76px;resize:vertical}button,a.btn{font:inherit;min-height:48px;padding:10px 18px;border-radius:8px;border:1px solid var(--dim);background:var(--card);color:var(--ink);cursor:pointer}
a.btn{display:inline-flex;align-items:center;text-decoration:none}button:hover,a.btn:hover{border-color:var(--ink)}
button.main,a.btn.main{background:var(--act);border-color:var(--act);color:var(--on);font-weight:600}.acts{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}form.in{flex:none}
:focus-visible{outline:2px solid var(--act);outline-offset:2px}summary{cursor:pointer;color:var(--act);padding:10px 0}
pre{white-space:pre-wrap;font:15px/1.5 system-ui,sans-serif;margin:4px 0}pre.code{font:12.5px/1.5 ui-monospace,monospace;background:var(--soft);padding:12px;border-radius:8px;white-space:pre;overflow-x:auto;overflow-wrap:normal}
table{width:100%;border-collapse:collapse}td,th{text-align:left;font-weight:400;padding:8px 8px 8px 0;border-top:1px solid var(--line);vertical-align:top}td.t{white-space:nowrap;padding-right:16px}td.n{text-align:right;white-space:nowrap;padding-right:0;font-variant-numeric:tabular-nums}
label.pick{display:flex;gap:12px;color:var(--ink);font-size:16px;border-top:1px solid var(--line);padding:12px 0;margin:0;cursor:pointer}.pick input{flex:none;width:20px;height:20px;margin:2px 0}
.wide{overflow-x:auto}dl{margin:8px 0}dt{color:var(--dim);font-size:15px;margin-top:12px}dd{margin:0;white-space:pre-wrap}
.top{display:flex;justify-content:space-between;gap:12px;align-items:baseline}progress{appearance:none;-webkit-appearance:none;display:block;width:100%;height:6px;border:0;border-radius:3px;background:var(--soft);margin:8px 0 20px;overflow:hidden}
progress::-webkit-progress-bar{background:var(--soft)}progress::-webkit-progress-value{background:var(--act)}progress::-moz-progress-bar{background:var(--act)}
.card{padding:24px;view-transition-name:card}.card h1{font-size:30px;line-height:1.2;letter-spacing:-.01em;margin:6px 0 12px;text-wrap:balance}.card details{border-top:1px solid var(--line);margin-top:16px}.card details+details{margin-top:0}
.facts{display:flex;flex-wrap:wrap;gap:6px 20px;padding:0;margin:16px 0;list-style:none;font-size:16px}.card .acts button{flex:1 1 auto}.card .acts button.main{flex:2 1 220px}
.why{display:grid;gap:8px;padding-bottom:8px}.why button{text-align:left}
.plain{margin:16px 0}.plain dt{margin-top:14px;font-weight:600}.plain dd{font-size:18px;line-height:1.45}
.msg{max-width:88%;border-radius:14px;padding:12px 16px;margin:0 0 12px;white-space:pre-wrap;background:var(--card);border:1px solid var(--line)}.msg.you{margin-left:auto;background:var(--soft);border-color:var(--soft)}
.offer{border:1px solid var(--act);border-radius:12px;padding:12px 16px 16px;margin:0 0 20px;max-width:88%}.offer p{white-space:pre-wrap}#end{scroll-margin-top:16px}.asks{display:flex;flex-wrap:wrap;gap:8px;margin:16px 0}
.flash{display:flex;justify-content:space-between;align-items:center;gap:12px;background:var(--soft);border-radius:12px;padding:10px 10px 10px 16px;margin:0 0 20px}.flash p{margin:0}
@media(min-width:560px){.why{grid-template-columns:1fr 1fr}.card{padding:32px}}
@media(prefers-reduced-motion:reduce){@view-transition{navigation:none}}
"""
NAV = (("/", "Today"), ("/ideas", "Ideas"), ("/builds", "Builds"), ("/projects", "Projects"), ("/more", "More"))
MORE = (("/report", "Weekly report", "What was found this week, and posting it to UpDesk"), ("/agents", "Agents", "What each agent is told, and your remarks for it"),
        ("/log", "Log", "Every job, failure and token used"), ("/settings", "Settings", "Timing, limits, models, and pausing the background work"))
# One tap is enough to say no. Each of these teaches the agents something different.
REASONS = ("Not important enough now", "Too big for what it gives", "We already have this", "I don't believe the evidence", "Not how we want to do it")


ASKS = ("Explain it more simply", "What could go wrong?", "Is there a smaller version?", "Should we do this now?")
TALK_MINUTES = 11  # two tries of four minutes, and some room. After that the answer is not coming.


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

    def page(self, title, here, body, refresh=""):
        here = "/more" if here in [m[0] for m in MORE] else here
        n = len(self.waiting())
        nav = "".join('<a href="%s"%s>%s%s</a>' % (u, ' aria-current="page"' if u == here else "", t, " <b>%d</b>" % n if u == "/" and n else "") for u, t in NAV)
        return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                '%s<title>%s · CoFounder</title><link rel="stylesheet" href="/style.css"></head><body><nav aria-label="Pages"><div>%s</div></nav><main>%s</main></body></html>'
                % ('<meta http-equiv="refresh" content="3;url=%s">' % e(refresh) if refresh else "", e(title), nav, body))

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
            doing = "Next: %s" % self.names[nxt[0]] if nxt else "Everything is up to date"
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
        out.append("Claude builds it" if i["kind"] == "code" else "You or your team do it")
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
        return "Claude builds it next." if not n else "Claude builds it after %d other%s." % (n, "" if n == 1 else "s")

    def tell(self):
        """One box to say anything, to one project or to all of them."""
        opts = '<option value="">All projects</option>' + "".join('<option value="%s">%s</option>' % (e(k), e(v)) for k, v in sorted(self.names.items(), key=lambda x: x[1].lower()))
        return '<h2>Tell CoFounder something</h2><p class="dim">A rule, a priority, something it got wrong. Every agent reads it from the next run.</p>' + self.form(
            "/tell", '<label for="tell">Your remark</label><textarea id="tell" name="text" maxlength="2000" required></textarea><label for="about">About</label><select id="about" name="about">%s</select>'
                     '<div class="acts"><button>Send remark</button></div>' % opts)

    def today(self, did=0, told=False):
        s, left = self.s, self.waiting()
        done = s.one("SELECT COUNT(*) n FROM ideas WHERE decided>=? AND status IN ('approved','rejected')", now().date().isoformat())["n"]
        b = [self.flash(did) if did else '<div class="flash" role="status"><p>Remark saved. The agents read it from their next run.</p></div>' if told else ""]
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
        return self.page("Today", "/", "".join(b) + self.tell())

    def card(self, i):
        yes = "Yes, build it" if i["kind"] == "code" else "Yes, we will do this"
        why = "".join('<button name="do" value="no%d" formnovalidate>%s</button>' % (n, e(x)) for n, x in enumerate(REASONS))
        ask = ('<label for="note">Your remark (optional)</label><textarea id="note" name="note" maxlength="4000" placeholder="%s">%s</textarea>'
               '<div class="acts"><button class="main" name="do" value="accept">%s</button><button name="do" value="later">Tomorrow</button></div>'
               '<details><summary>No, because…</summary><div class="why">%s</div></details>') % (
                   "What to change, what to watch out for" if i["kind"] == "code" else "Who does it, by when", e(i["reason"]), yes, why)
        return '<article class="card"><div class="dim">%s</div><h1>%s</h1>%s%s<div class="acts"><a class="btn" href="/idea/%d/talk">%s</a></div>%s<details><summary>Technical details</summary><p class="dim">#%d %s</p>%s%s</details></article>' % (
            e(self.names.get(i["project"], i["project"])), e(i["pitch"] or i["title"]), self.plain(i), self.facts(i), i["id"], "Carry on talking about it" if self.s.talk(i["id"]) else "Talk it over first",
            self.form("/idea/%d/decide" % i["id"], ask),
            i["id"], e(i["title"]), '<p class="dim">How we will know it worked: %s</p>' % self.moves(i), self.evidence(i))

    def plain(self, i):
        """The idea in the founder's words: what they get comes first."""
        rows = [("What you get", i["gain"]), ("Today", i["cost"] or i["problem"]), ("What we would do", i["plan"]), ("The catch", i["doubt"])]
        return '<dl class="plain">%s</dl>' % "".join("<dt>%s</dt><dd>%s</dd>" % (k, e(v)) for k, v in rows if v)

    # --- talking about one idea
    def thinking(self, said):
        return bool(said) and said[-1]["who"] == "you" and (now() - datetime.datetime.fromisoformat(said[-1]["at"])).total_seconds() < TALK_MINUTES * 60

    def talk(self, i):
        said, can, here = self.s.talk(i["id"]), engine.offers(i), "/idea/%d" % i["id"]
        busy = self.thinking(said)
        b = ['<div class="dim">%s · %s</div><h1>%s</h1>' % (e(self.names.get(i["project"], i["project"])), e(STATUS[i["status"]]), e(i["pitch"] or i["title"])),
             "<details%s><summary>The idea in short</summary>%s</details>" % ("" if said else " open", self.plain(i))]
        for m in said:
            end = ' id="end"' if m is said[-1] else ""
            if m["who"] == "error":
                b.append('<div class="warn"%s>%s</div>' % (end, e(m["text"])))
                continue
            b.append('<div class="msg%s"%s>%s</div>' % (" you" if m["who"] == "you" else "", end, e(m["text"])))
            if m["used"]:
                b.append('<p class="dim">You chose: %s</p>' % e(m["used"]))
            elif m["offer"] in can and m is said[-1]:
                b.append('<div class="offer">%s%s</div>' % ('<div class="dim">This is what will be recorded</div><p>%s</p>' % e(m["note"]) if m["note"] else "",
                                                            self.button(here + "/offer", can[m["offer"]][0], True, m=m["id"])))
        if busy:
            b.append('<p class="dim" role="status">CoFounder is reading the code and thinking. This usually takes under a minute, and you can leave this page.</p>')
            return self.page("Talk", "/", "".join(b), refresh="%s/talk?at=%d#end" % (here, now().timestamp()))  # a new address each time: with only #end the browser would jump, not load
        if said and said[-1]["who"] == "you":
            b.append('<div class="warn">No answer came. Send your message again.</div>')
        asks = "".join(self.button(here + "/say", x, text=x) for x in ASKS if x not in [m["text"] for m in said])
        b.append('<div class="asks">%s</div>' % asks if asks else "")
        again = said[-2]["text"] if len(said) > 1 and said[-1]["who"] == "error" else said[-1]["text"] if said and said[-1]["who"] == "you" else ""
        b.append(self.form(here + "/say", '<label for="text">Your message</label><textarea id="text" name="text" maxlength="4000" required>%s</textarea><div class="acts"><button class="main">Send</button>'
                                          '<a class="btn" href="%s">%s</a></div>' % (e(again), "/" if i["status"] == "proposed" else here, "Back to the decision" if i["status"] == "proposed" else "Back to the idea")))
        return self.page("Talk", "/", "".join(b))

    def built_card(self, i):
        n = len(json.loads(i["found"]))
        return ('<article class="card"><div class="dim">%s · built and ready</div><h1>%s</h1><p>%s</p><div class="acts"><a class="btn main" href="/idea/%d">Look at the change</a>%s</div></article>') % (
            e(self.names.get(i["project"], i["project"])), e(i["pitch"] or i["title"]),
            "Claude finished it, and the project's checks ran. The reviewer found %d problem%s for you to decide on." % (n, "" if n == 1 else "s") if n else
            "Claude finished it, the project's checks ran and the reviewer found no problems. It is not live until you take it.", i["id"], self.button("/idea/%d/later" % i["id"], "Tomorrow"))

    def all_done(self, done):
        s, count = self.s, lambda *st: len(self.s.ideas(*st))
        code = engine.build_queue(s)
        nxt = [self.names[x] for x in engine.due(s) if x in self.names]
        b = ['<article class="card"><h1>%s</h1>' % ("That is everything for today" if done else "Nothing needs you right now")]
        if done:
            b.append("<p>You made %d decision%s.</p>" % (done, "" if done == 1 else "s"))
        b.append("<h3>What happens next</h3><p>%s</p>" % (
            "Claude builds “%s” when the Mac is idle and plugged in. You will see it here when it is ready.%s" % (e(code[0]["pitch"] or code[0]["title"]), " %d more after it, one a day at most." % (len(code) - 1) if len(code) > 1 else "") if code else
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

    def more(self):
        return self.page("More", "/more", "<h1>More</h1>%s%s" % (self.status(), "".join('<div class="row"><div><h3><a href="%s">%s</a></h3><span class="dim">%s</span></div></div>' % m for m in MORE)))

    def head(self, i):
        bits = [self.names.get(i["project"], i["project"]), "code" if i["kind"] == "code" else "needs people", "score %g" % i["score"]]
        return '<div class="dim">%s</div><h3><a href="/idea/%d">#%d %s</a></h3>' % (e(" · ".join(bits)), i["id"], i["id"], e(i["pitch"] or i["title"]))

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
            b += ['<div class="row"><div>%s</div>%s</div>' % (self.head(i), "" if i["build"] else self.button("/idea/%d/build" % i["id"], "Build now")) for i in code]
        old = [i for i in reversed(s.rows("SELECT * FROM ideas WHERE status IN ('rejected','expired','killed','parked') ORDER BY id"))][:60]
        if old:
            b.append("<h2>Earlier</h2><details><summary>Rejected, expired and killed (%d)</summary>%s</details>" % (
                len(old), "".join('<div class="row"><div>%s<span class="dim">%s%s</span></div></div>' % (self.head(i), STATUS[i["status"]], ": " + e(i["reason"] or i["critic"])[:300] if i["reason"] or i["critic"] else "") for i in old)))
        return self.page("Ideas", "/ideas", "".join(b))

    def idea(self, i):
        p = self.s.project(i["project"])
        b = ['<div class="dim"><a href="/project/%s">%s</a> · %s · %s</div><h1>%s</h1><p class="dim">#%d %s</p>' % (e(p["slug"]), e(p["name"]), e(i["division"]), e(STATUS[i["status"]]), e(i["pitch"] or i["title"]), i["id"], e(i["title"] if i["pitch"] else "")),
             self.plain(i), '<div class="acts"><a class="btn" href="/idea/%d/talk">Talk it over</a></div>' % i["id"]]
        if i["outcome"]:
            b.append("<p><b>Result:</b> %s</p>" % e(i["outcome"]))
        if i["reason"]:
            b.append("<p><b>Your notes:</b> %s</p>" % e(i["reason"]))
        st = i["status"]
        if st in ("proposed", "rejected", "expired", "parked", "killed"):
            b.append(self.decide(i, "Accept" if st == "proposed" else "Accept after all"))
        if st == "approved" and i["kind"] == "people":
            b.append("<h2>Checklist</h2>" + self.checklist(i))
        if st in ("approved", "build_failed") and i["kind"] == "code":
            b.append(self.decide(i, "Save notes" if st == "approved" else "Try again with these notes"))
            if st == "approved" and not i["build"]:
                b.append('<div class="acts">%s</div>' % self.button("/idea/%d/build" % i["id"], "Build now"))
        if i["build_note"]:
            b.append("<h2>Build</h2><pre>%s</pre>" % e(i["build_note"]))
        found = json.loads(i["found"])
        if st == "built" and found:
            b.append('<h2>The reviewer found %d problem%s</h2><p>Nothing here is fixed unless you tick it.</p>' % (len(found), "" if len(found) == 1 else "s"))
            b.append(self.form("/idea/%d/fix" % i["id"], "".join('<label class="pick"><input type="checkbox" name="f%d" value="1"><span>%s</span></label>' % (n, e(x)) for n, x in enumerate(found))
                               + '<div class="acts"><button class="main">Fix the ticked ones</button></div>'))
        if st == "built":
            repo, br = github.folder(p, "repo"), i["branch"]
            b.append('<p>Nothing was pushed, merged or deployed. To take it, run this in your own copy of %s:</p><pre class="code">git fetch %s %s:%s\ngit diff %s...%s</pre>' % (
                e(p["name"]), e(repo), e(br), e(br), e(p["branch"]), e(br)))
            b.append('<div class="acts">%s</div><p class="dim">Shipping is noticed by itself once the change reaches %s.</p>' % (self.button("/idea/%d/shipped" % i["id"], "It is live, start measuring", True), e(p["branch"])))
            b.append(self.form("/idea/%d/decide" % i["id"], '<label for="n">Reason for rejecting this build</label><textarea id="n" name="note" maxlength="4000" required></textarea><div class="acts"><button name="do" value="reject">Reject</button></div>'))
        diff = read(github.folder(p, "diffs", "idea-%d.diff" % i["id"])) if i["branch"] else ""
        if diff:
            b.append('<h2>Changes</h2><pre class="code" tabindex="0">%s</pre>' % e(diff[:200000]))
        b.append('<details><summary>Technical details</summary><p class="dim">How we will know it worked: %s</p>%s</details>' % (self.moves(i), self.evidence(i)))
        return self.page(i["title"], "/builds" if i["branch"] else "/ideas", "".join(b))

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
            b.append('<div class="row"><div><h3><a href="/project/%s">%s</a></h3><span class="dim">%s · reviewed %s · %d commits in 60 days%s</span></div>%s</div>' % (
                e(p["slug"]), e(p["name"]), e(self.health(p)), e(day(p["reviewed"])), p["commits"], " · private" if p["private"] else "",
                self.button("/project/%s/switch" % p["slug"], on)))
        wait = [p for p in self.s.projects() if not p["send_ok"]]
        if wait:
            b.append("<h2 id=\"private\">Private code</h2><p>Reviews send code to Antigravity (Google). Secrets, databases, data files and contact details are taken out first. These private projects wait for your OK:</p>")
            b += ['<div class="row"><div>%s<br><span class="dim">%s</span></div>%s</div>' % (e(p["name"]), e(p["repo"]), self.button("/project/%s/send" % p["slug"], "Allow", ok=1)) for p in wait]
        return self.page("Projects", "/projects", "".join(b))

    def project(self, p):
        slug, s = p["slug"], self.s
        cur, old = s.snapshot(slug), s.snapshot(slug, 7)
        b = ["<h1>%s</h1>" % e(p["name"]), '<p class="dim">%s · %s · reviewed %s</p>' % (e(p["repo"]), "private" if p["private"] else "public", e(day(p["reviewed"]))),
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
                b.append("<details><summary>Its own checks</summary>%s</details>" % "".join("<p><b>%s</b></p><pre>%s</pre>" % (e(k), e(v)) for k, v in ch.items()))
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
        for title, f in (("What CoFounder knows about it", "brain.md"), ("Lessons from your decisions", "lessons.md")):
            if read(github.folder(p, f)):
                b.append("<details><summary>%s</summary><pre>%s</pre></details>" % (title, e(read(github.folder(p, f)))))
        held = json.loads(p["withheld"] or "[]")
        if held:
            b.append("<details><summary>Files kept from every model (%d)</summary><pre>%s</pre></details>" % (len(held), e("\n".join(held))))
        return self.page(p["name"], "/projects", "".join(b))

    def builds(self):
        s, b = self.s, ["<h1>Builds and results</h1>"]
        used = engine.Engine.builds_today(self)
        b.append('<p class="dim">Claude built %d of %d allowed today.</p>' % (used, setting(s, "claude_builds_per_day")))
        now_ = [i for i in s.ideas("approved") if i["build"]]
        for title, rows, none in (("Being built", now_, ""), ("Ready for you to review", s.ideas("built"), "No builds are ready."), ("Could not be built", s.ideas("build_failed"), ""),
                                  ("Shipped, being measured", s.ideas("shipped"), ""), ("Results", s.ideas("measured"), "No results yet. Shipped ideas are measured after 14 days.")):
            if rows or none:
                b.append("<h2>%s</h2>" % title)
            for i in rows:
                extra = i["outcome"] or ("live since %s" % day(i["shipped"]) if i["shipped"] else "step: %s" % json.loads(i["build"])["phase"] if i["build"] else "")
                mood = "good" if extra.startswith("better") else "bad" if extra.startswith("worse") else "dim"
                b.append('<div class="row"><div>%s<span class="%s">%s</span></div></div>' % (self.head(i), mood, e(extra)))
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
        b = ["<h1>Agents</h1><h2>For all agents</h2>", self.form("/tell", '<label for="all">What you told all of them</label><textarea id="all" name="all" maxlength="20000">%s</textarea><div class="acts"><button>Save</button></div>' % e(read(path("notes.md")))),
             "<h2>For one agent</h2><p>Remarks are added to that agent's instructions from its next run.</p>"]
        for a, (who, what) in engine.AGENTS.items():
            key = "model_" + ("retro" if a == "shared" else a)
            b.append('<div class="box"><h3>%s</h3><div class="dim">%s · %s · %s</div><details><summary>Instructions</summary><pre>%s</pre></details>%s</div>' % (
                a.capitalize(), e(what), who, e(setting(self.s, key)), e(agy.template(a)),
                self.form("/agent/%s" % a, '<label for="%s">Your remarks</label><textarea id="%s" name="text" maxlength="8000">%s</textarea><div class="acts"><button>Save remarks</button></div>' % (a, a, e(self.s.remark(a))))))
        b.append("<details><summary>What every agent is told first</summary><pre>%s</pre></details>" % e(agy.template("common")))
        if read(path("shared.md")):
            b.append("<details><summary>Lessons that hold for all projects</summary><pre>%s</pre></details>" % e(read(path("shared.md"))))
        return self.page("Agents", "/agents", "".join(b))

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

    def settings(self, error=""):
        f = []
        for k, (default, kind, low, high, label) in SETTINGS.items():
            v = setting(self.s, k)
            if kind == "day":
                box = '<select id="%s" name="%s">%s</select>' % (k, k, "".join("<option%s>%s</option>" % (" selected" if d == v else "", d) for d in DAYS))
            elif kind == "yesno":
                box = '<select id="%s" name="%s">%s</select>' % (k, k, "".join("<option%s>%s</option>" % (" selected" if d == v else "", d) for d in ("Yes", "No")))
            elif kind == "int":
                box = '<input id="%s" type="number" name="%s" value="%s" min="%s" max="%s" required>' % (k, k, e(v), low, high)
            else:
                box = '<input id="%s" type="text" name="%s" value="%s" autocapitalize="off" spellcheck="false">' % (k, k, e(v))
            f.append('<label for="%s">%s</label>%s' % (k, e(label), box))
        paused = self.s.get("paused")
        return self.page("Settings", "/settings", "<h1>Settings</h1>%s%s<h2>Background work</h2><p>%s</p><div class=\"acts\">%s</div>" % (
            '<div class="warn">%s</div>' % e(error) if error else "", self.form("/settings", "".join(f) + '<div class="acts"><button class="main">Save</button></div>'),
            "Paused." if paused else "On.", self.button("/pause", "Resume" if paused else "Pause", on=0 if paused else 1)))

    def get(self, u, q=None):
        q = q or {}
        if u == "/":
            self.s.set("news", "")
            return self.today(int(q["did"]) if re.match(r"^\d{1,9}$", q.get("did", "")) else 0, "told" in q)
        fixed = {"/ideas": self.ideas, "/more": self.more, "/projects": self.projects, "/builds": self.builds, "/report": self.report, "/agents": self.agents, "/log": self.log, "/settings": self.settings}
        if u in fixed:
            return fixed[u]()
        m = re.match(r"^/idea/(\d{1,9})$", u)
        if m and self.s.idea(int(m.group(1))):
            return self.idea(self.s.idea(int(m.group(1))))
        m = re.match(r"^/idea/(\d{1,9})/talk$", u)
        if m and self.s.idea(int(m.group(1))):
            return self.talk(self.s.idea(int(m.group(1))))
        m = re.match(r"^/project/([a-z0-9-]+)$", u)
        if m and self.s.project(m.group(1)):
            return self.project(self.s.project(m.group(1)))
        raise NotFound()

    # --- changes. Each returns the page to show next.
    def post(self, u, f):
        s = self.s
        m = re.match(r"^/idea/(\d{1,9})/(decide|tick|shipped|build|fix|later|undo|say|offer)$", u)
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
            return self.change_project(p, m.group(2), f)
        m = re.match(r"^/agent/(\w+)$", u)
        if m and m.group(1) in engine.AGENTS:
            s.write("INSERT INTO remarks VALUES(?,?) ON CONFLICT(agent) DO UPDATE SET text=excluded.text", m.group(1), f.get("text", "").strip()[:8000])
            return "/agents"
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
            return "/?told=1"
        if u == "/settings":
            new = {k: check_setting(k, f[k]) for k in SETTINGS if k in f}
            both = dict({k: setting(s, k) for k in SETTINGS}, **new)
            if both["model_scan"] == both["model_critic"]:
                raise Problem("The model that challenges ideas must differ from the one that finds them.")
            for k, v in new.items():
                s.set("set:" + k, v)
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
            elif f.get("do") == "accept":
                steps = i["steps"]
                if i["kind"] == "people" and json.loads(steps) == []:
                    steps = json.dumps([{"text": x.strip(), "done": False} for x in re.split(r"(?<=[.;])\s+|\n+", i["sharper"] or i["proposal"]) if x.strip()][:10])
                ok = s.move(i["id"], ("proposed", "approved", "rejected", "expired", "parked", "killed", "build_failed"), status="approved", reason=note, decided=now().isoformat(), steps=steps)
            else:
                raise Problem("Choose Accept or Reject.")
            if not ok:
                raise Problem("This idea has moved on: it is now “%s”." % STATUS[s.idea(i["id"])["status"]].lower())
            return "/?did=%d" % i["id"] if i["status"] == "proposed" else here
        if what == "say":
            text = f.get("text", "").replace("\r\n", "\n").strip()[:4000]
            if not text:
                raise Problem("Write your message first.")
            if self.thinking(s.talk(i["id"])):
                raise Problem("CoFounder is still answering your last message.")
            s.say(i["id"], "you", text)
            start("talk", str(i["id"]))
            return here + "/talk#end"
        if what == "offer":
            return self.take_offer(i, f.get("m", ""))
        if what == "later":
            return self.put_off(i)
        if what == "undo":
            if i["later"] > now().date().isoformat():
                s.update(i["id"], later="")
            elif i["branch"] or i["build"] or i["decided"][:10] != now().date().isoformat() or not s.move(i["id"], ("approved", "rejected"), status="proposed", decided="", reason=i["reason"] if i["status"] == "approved" else ""):
                raise Problem("This can no longer be undone here. Open the idea to change it.")
            return "/"
        if what == "tick":
            steps, n = json.loads(i["steps"]), f.get("n", "")
            if i["status"] != "approved" or not n.isdigit() or int(n) >= len(steps):
                raise Problem("That checklist item is gone.")
            steps[int(n)]["done"] = not steps[int(n)]["done"]
            s.update(i["id"], steps=json.dumps(steps))
            return "/" if f.get("back") == "today" else here
        if what == "shipped":
            if i["status"] not in ("approved", "built", "build_failed"):
                raise Problem("Only an accepted idea can be marked as live.")
            engine.Engine(s).ship(i)
            return here
        if what == "fix":
            chosen = [n for n in range(len(json.loads(i["found"]))) if f.get("f%d" % n)]
            if i["status"] != "built":
                raise Problem("There is no finished build to fix.")
            if not chosen:
                raise Problem("Tick at least one problem to fix.")
            if not engine.Engine(s).fix(i, chosen):
                raise Problem("This idea has moved on.")
            return "/builds"
        if i["status"] != "approved" or i["kind"] != "code":
            raise Problem("Only an accepted code idea can be built.")
        if not engine.Engine(s).may_build(i):
            raise Problem("Claude has already built today. This one is next in line.")
        start("build", str(i["id"]))
        return "/builds"

    def remember(self, p, text):
        where = github.folder(p, "founder.md") if p else path("notes.md")
        save(where, (read(where).rstrip() + "\n- %s (%s)\n" % (text.replace("\n", "\n  "), day(now().isoformat()))).lstrip())

    def take_offer(self, i, n):
        """The button under the last answer. What it does is read from the saved message, never from the form."""
        said, can = self.s.talk(i["id"]), engine.offers(i)
        m = said[-1] if said else None
        if not m or str(m["id"]) != n or m["used"] or m["offer"] not in can:
            raise Problem("This button is out of date. Open the conversation again.")
        do, note = m["offer"], m["note"]
        if do == "remember":
            self.remember(self.s.project(i["project"]), note)
            there = "/idea/%d/talk#end" % i["id"]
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
        self.s.write("UPDATE talk SET used=? WHERE id=?", can[do][0], m["id"])
        return there

    def put_off(self, i, note=None):
        f = {"later": (now().date() + datetime.timedelta(days=1)).isoformat()}
        if note is not None:
            f["reason"] = note
        if not self.s.move(i["id"], ("proposed", "built"), **f):
            raise Problem("This idea has moved on.")
        return "/?did=%d" % i["id"]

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
                          "Content-Security-Policy": "default-src 'none'; style-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"}, **headers).items():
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
            return self.answer(200, CSS, "text/css")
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

    def log_message(self, *a):
        pass


def serve():
    os.makedirs(path("logs"), exist_ok=True)
    Store(path("state.db")).close()
    token()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    srv.daemon_threads = True
    print(now().isoformat(), "dashboard on http://127.0.0.1:%d" % PORT, flush=True)
    srv.serve_forever()
