"""The loop: measure, learn, understand, scan, challenge, then you decide, build, and measure again after 14 days."""
import concurrent.futures as cf
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import traceback

import agy
import checks
import claude
import github
import safe
import sense
import updesk
from conf import (CLAUDE_MODELS, clock, is_claude, moment, DAYS, EXPIRE_DAYS, HOME, MAX_CHANGED_LINES, MAX_WAITING, MEASURE_AFTER_DAYS, PORT, SCANS_PER_REVIEW, ago, now, path,
                  plain_markdown, read, save, setting, sh)
from store import plain_lines, ACCEPTED, Job, Store

TEXT = {"type": "string"}
SCORE = {"type": "integer", "minimum": 1, "maximum": 5}
PHASES = {"prepare": "getting ready", "write": "making the change", "check": "testing it", "review": "a second look", "commit": "finishing"}
STEPS = ("update", "measure", "learn", "understand", "scan", "challenge", "explain")

# agent: (engine, what it does). The Agents page lists these; each has a prompt file of the same name.
AGENTS = {
    "brain": ("Antigravity", "Studies a project and writes down how it works"),
    "scan": ("Antigravity", "Looks for improvements in one area at a time"),
    "critic": ("Antigravity", "Tries to kill each idea; only the best survive"),
    "explain": ("Antigravity", "Puts each idea in plain words: what you get, and the catch"),
    "talk": ("Antigravity or Claude", "Talks an idea through with you, reading the code as it goes"),
    "desk": ("Antigravity or Claude", "Your chief of staff: knows every project and what comes next"),
    "retro": ("Antigravity", "Turns your decisions and the results into lessons"),
    "shared": ("Antigravity", "Finds lessons that hold for several projects"),
    "build": ("Antigravity or Claude", "Writes a change you accepted"),
    "review": ("Antigravity", "Checks a finished change before you see it"),
}
DIVISIONS = {
    "user-experience": "The main journeys of the people who use this product, on a phone first: finding, doing, finishing, returning.",
    "reliability": "Correctness bugs, lost or wrong data, failure handling, missing tests on code that matters.",
    "speed": "Slowness people feel: slow phones and networks, heavy pages, slow queries, work done twice.",
    "security-privacy": "Accounts, permissions, exposed data, unsafe input, privacy of children and staff, accessibility.",
    "saving-work": "Manual work this product could take away from the people who run it.",
    "adoption": "Why someone who should use this does not, or stops. Discovery, sharing, onboarding.",
    "simplicity": "Code or features that cost more than they give: duplication, dead code, things to remove.",
    "new-bets": "The next thing this product should do. Start with the smallest version that proves people want it.",
}
UPNOTES_DIVISIONS = {
    "student-experience": "The phone-first journey from opening the site to reading the right page: finding, filtering, reading, returning. Speed counts as experience.",
    "learning-content": "What is in the library and what is missing: classes, subjects, chapters, material types, naming, quality. Which files students really open and why.",
    "growth-discovery": "How students and parents find and share UpNotes: search engines, WhatsApp previews and sharing, installable app, school channels.",
    "teacher-operations": "Uploading, filing, correcting and understanding the library from the admin panel. Saving teachers time.",
    "engagement-community": "Reasons to come back: revision plans, progress, exam calendar, notices, streaks that are honest and not manipulative.",
    "engineering-performance": "Reliability, speed on slow phones and networks, sync and search quality, correctness bugs, simplicity of the Go code.",
    "trust-safety": "Children's privacy, account and admin security, copyright of uploaded material, accessibility.",
    "new-bets": "Adjacent digital products UpNotes could grow into for a CBSE school (doubt solving, tests, parent view, school systems). Start with the smallest version that proves demand.",
}


def obj(**props):
    return {"type": "object", "properties": props, "required": list(props)}


class Pause(Exception):
    """Not a failure: work stops here and carries on later."""


class Spent(Pause):
    """A limit is used up. until: when it is full again."""
    def __init__(self, why, until):
        super().__init__(why)
        self.until = until


# --- is this a good moment?

def idle_seconds():
    _, out = sh(["/usr/sbin/ioreg", "-c", "IOHIDSystem", "-r", "-d", "1"], timeout=20)
    m = re.search(r'"HIDIdleTime"\s*=\s*(\d+)', out)
    return int(m.group(1)) / 1e9 if m else 0


def plugged_in():
    return "'AC Power'" in sh(["/usr/bin/pmset", "-g", "batt"], timeout=20)[1]


def why_wait(store):
    """'' when background work may run now, otherwise the reason in plain words."""
    if store.get("paused"):
        return "Paused"
    if not plugged_in():
        return "Waiting: the Mac is on battery"
    if shutil.disk_usage(path()).free < 3e9:
        return "Waiting: this Mac has less than 3 GB of free space"
    need = setting(store, "idle_minutes")
    if idle_seconds() < need * 60:
        return "Waiting until the Mac has been idle for %d minutes" % need
    return ""


def build_queue(store):
    """Accepted code ideas in the order they will be built: work under way, then your oldest decision."""
    waiting = [i for i in store.ideas("approved") if i["kind"] == "code" and store.project(i["project"])["send_ok"]]
    return sorted(waiting, key=lambda i: (not i["build"], i["decided"]))


# New work the founder asks for in a conversation. Pressing the button is the approval, so it skips the Decide page.
ADD = {"add": ("Add this task and build it", "adds a NEW task to this project and puts it in line to be built. First line of the note: what gets better, at most 9 words. Lines after it: what to do"),
       "todo": ("Add to my list", "puts things the founder or the team must do themselves on the founder's own list. The note holds one thing on each line, short, starting with a verb, and nothing else")}


def add_task(store, slug, note):
    """A task for the builder that the founder asked for, already accepted. Its id, or None when the project has one like it."""
    lines = plain_lines(note)
    if len(lines) == 1:  # all in one line: the first sentence names it
        lines = re.split(r"(?<=[.!?:])\s+", lines[0], maxsplit=1)
    if not lines:
        return None
    title = lines[0].rstrip(".:")[:120]
    n = store.add_idea(slug, "founder", {"title": title, "kind": "code", "problem": "", "evidence": "", "proposal": "\n".join(lines[1:] or lines), "source": "You asked for this",
                                         "metric": sense.BY_HAND, "expected": "See if it does what you asked for."})
    if n:
        store.update(n, status="approved", pitch=title, decided=now().isoformat())
    return n


def offers(i):
    """{what: (button, what it does)}: everything that can be decided about an idea as it stands now."""
    st, code, out = i["status"], i["kind"] == "code", {}
    if st == "approved":
        out["accept"] = ("Add this to the plan", "adds the note to the plan they already accepted")
    elif st in ("proposed", "rejected", "expired", "parked", "killed", "build_failed"):
        out["accept"] = ("Yes, build it this way", "accepts the idea; it is then built, following the note") if code else ("Yes, we will do this", "accepts the idea as a checklist for people, with the note")
    if st == "built":
        out["fix"] = ("Change it like this", "sends the finished change back to the builder to do what the note says, and nothing else")
    if st in ("proposed", "approved") and not i["build"]:
        out["change"] = ("Change the task", "rewrites this task without deciding anything else. The note replaces " + ("your earlier notes, so it must hold everything that still counts" if code else "the checklist: one step on each line, including the steps that stay, word for word"))
    if st in ("proposed", "approved", "built", "build_failed"):
        out["reject"] = ("No, drop this idea", "rejects the idea; the note is the reason, and CoFounder learns from it")
    if st in ("proposed", "built"):
        out["later"] = ("Ask me again tomorrow", "puts the idea away until tomorrow")
    out.update(ADD)
    out["remember"] = ("Remember this rule", "saves the note as a lasting rule for every agent on this project; only for something that holds beyond this idea")
    return out


def desk_offers(store):
    """The same decisions for every open idea at once, plus the work you can start by hand."""
    out, queue = {}, [i["id"] for i in build_queue(store)]
    for i in store.ideas("proposed", "approved", "built", "build_failed"):
        what = i["pitch"] or i["title"]
        if not store.project(i["project"])["send_ok"]:
            continue
        for k, v in offers(i).items():
            if k != "remember" and k not in ADD:
                out["%s %d" % (k, i["id"])] = ("%s: %s" % (v[0], what), v[1])
        if i["id"] in queue and json.loads(i["build"] or "{}").get("phase", "prepare") == "prepare":
            out["build %d" % i["id"]] = ("Complete now: %s" % what, "starts building this accepted idea now, or right after the work under way; the day's limit does not hold it back")
    for p in store.projects():
        if p["enabled"] and p["send_ok"]:
            out["add " + p["slug"]] = ("%s: %s" % (ADD["add"][0], p["name"]), ADD["add"][1].replace("this project", p["name"]))
            out["review " + p["slug"]] = ("Review %s now" % p["name"], "sends the agents through this project now; takes 5 to 10 minutes and part of the weekly quota")
    out["todo"] = ADD["todo"]
    out.update({"done %d" % x["id"]: ("Mark as done: " + x["text"], "ticks this off the founder's own list") for x in store.todos()})
    out["remember"] = ("Remember this rule", "saves the note as a lasting rule for every agent on every project")
    return out


def should_open(store):
    """True once a day at most, when the person is back at the Mac and something new waits for them."""
    if not store.get("news") or store.get("paused") or setting(store, "open_by_itself") != "Yes" or store.get("opened") == now().date().isoformat():
        return False
    return idle_seconds() < 60


# --- which project is next

def due(store, today=None):
    """Projects to review, best first: those that have waited a full extra week, then the most active."""
    t = today or now()
    out = []
    for p in store.projects():
        if not p["enabled"] or not p["send_ok"]:
            continue
        since = datetime.datetime.fromisoformat(p["reviewed"] or p["first_seen"])
        days = (t.date() - since.date()).days
        if p["reviewed"] and days < 7:
            continue
        waited = days - 7 if p["reviewed"] else days  # days since it first could have been reviewed
        late = waited >= 6
        out.append(((0, -waited, -p["commits"]) if late else (1, -p["commits"], 0), p["slug"]))
    return [s for _, s in sorted(out)]


def on_hold(store):
    """Why no new review starts: '' or what has to be finished first. People's checklists do not hold anything up."""
    if setting(store, "pending_first") != "Yes":
        return ""
    on = {p["slug"] for p in store.projects() if p["enabled"] and p["send_ok"]}
    count = lambda ideas: sum(1 for i in ideas if i["project"] in on)
    left = ((count(build_queue(store)), "to build"), (count(store.ideas("built", "build_failed")), "for you to check"), (count(store.ideas("proposed")), "for you to decide"))
    left = ", ".join("%d %s" % x for x in left if x[0])
    return "Finishing pending work before new ideas: " + left if left else ""


def rush(store, n):
    """Complete now: you pressed it, so it goes first and the day's limit does not apply. Quotas still do."""
    if not store.get("rush:%d" % n):
        store.set("rush:%d" % n, datetime.datetime.now().isoformat())


def rushed(store):
    """What you asked to complete now, in the order you pressed."""
    return [int(r["k"][5:]) for r in store.rows("SELECT k FROM kv WHERE k LIKE 'rush:%' AND v!='' ORDER BY v")]


def builder(store, i=None):
    """Who writes the code: your choice for this idea, else the one in Settings. It may change between two attempts."""
    return (i and store.get("builder:%d" % i["id"])) or setting(store, "builder")


def writer(store, i):
    """The model that writes this idea's code: the one you switched to after a limit, else the one in Settings."""
    return store.get("model:%d" % i["id"]) or setting(store, "model_build" if builder(store, i) == "Claude" else "model_build_agy")


def second(model):
    """A Claude model to review what another Claude model wrote."""
    return "opus" if "sonnet" in model else "sonnet"


def spent(store, model):
    """(why, when it is full again) while a limit keeps this model from working, else None. From the last reading."""
    who, name = ("claude", "Claude") if is_claude(model) else ("agy", "Antigravity")
    at, out = store.get("quota_at:claude" if who == "claude" else "quota_at"), []
    for limit, left, again in json.loads(store.get("limits:" + who) or "[]"):
        week, only = "week" in limit.lower(), re.search(r"\((.+?)\)", limit)
        if who == "claude" and only and "all" not in only.group(1).lower() and not any(m in model and m in only.group(1).lower() for m, _ in CLAUDE_MODELS):
            continue  # this limit is about another Claude model
        if left > 0 and not (week and left < setting(store, who + "_min_quota")):
            continue
        until = moment(again) or (datetime.datetime.fromisoformat(at) + datetime.timedelta(hours=1)).isoformat() if at else ""
        if until > ago(minutes=2):  # the time has no seconds, so give it a moment
            out.append((until, "%s has only the part of its week left that is kept for you" % name if left > 0 else "%s's %s limit is used up" % (name, "weekly" if week else "short")))
    return (max(out)[1], max(out)[0]) if out else None


def stuck(store, i):
    """What keeps this accepted idea from being built now: (why, until), or None."""
    w = writer(store, i)
    by_claude = is_claude(w) and store.get("model:%d" % i["id"])  # after a switch Claude may review too
    return spent(store, w) or (None if by_claude else spent(store, setting(store, "model_review")))


def ways_on(store, i):
    """[model, label] you can switch this idea to right now."""
    w, out = writer(store, i), []
    for m, label in CLAUDE_MODELS[:2]:
        if not spent(store, m) and (m != w or not store.get("model:%d" % i["id"])):
            out.append([m, label])
    a = setting(store, "model_build_agy")
    if is_claude(w) and not spent(store, a):
        out.append([a, "Antigravity"])
    return out


def switch(store, i, model):
    """This one idea goes on with another model. Settings stay as they are."""
    store.set("builder:%d" % i["id"], "Claude" if is_claude(model) else "Antigravity")
    store.set("model:%d" % i["id"], model)
    store.set("resume:%d" % i["id"], "")


def resume(store):
    """Puts back in line what waited for a limit that is full again by now."""
    for r in store.rows("SELECT k,v FROM kv WHERE k LIKE 'resume:%' AND v!=''"):
        if r["v"] <= ago(minutes=2):
            store.set(r["k"], "")
            rush(store, int(r["k"][7:]))


def read_claude(store):
    """Claude's weekly % left, or None when it cannot be read."""
    found = claude.limits()
    if found:
        store.set("limits:claude", json.dumps(found))
        store.set("quota_at:claude", now().isoformat())
    return claude_left(found)


def claude_left(found):
    week = [left for name, left, _ in found if "week" in name]
    return min(week) if week else None


class Engine:
    def __init__(self, store=None, forced=False):
        os.makedirs(HOME, mode=0o700, exist_ok=True)
        self.store = store or Store(path("state.db"))
        self.forced = forced
        self.quota_at = None

    def checkpoint(self):
        """Called between steps. Work you started yourself does not wait for the Mac to be idle."""
        why = "You stopped it" if self.store.get("stop") else "" if self.forced else why_wait(self.store)
        if why:
            raise Pause(why)

    # --- Antigravity
    def need_agy(self, recent=0):
        """Stops the work when Antigravity is signed out or too little of its weekly quota is left."""
        if self.quota_at and (now() - self.quota_at).total_seconds() < 300:
            return
        left = self.store.get("quota")
        if recent and left.isdigit() and int(left) >= setting(self.store, "agy_min_quota") and self.store.get("quota_at") > ago(seconds=recent):
            return  # read a moment ago: a conversation should not wait for it again
        try:
            left = agy.weekly_quota()
        except agy.SignIn as e:
            self.block("agy", str(e))
        self.store.set("quota", "" if left is None else left)
        if left is not None and agy.limits:
            self.store.set("limits:agy", json.dumps(agy.limits))
        self.store.set("quota_at", now().isoformat())
        if left is None:
            self.block("agy", "Antigravity's quota could not be read, so no agent ran.")
        low = setting(self.store, "agy_min_quota")
        held = spent(self.store, setting(self.store, "model_review"))
        if left < low:
            self.block("agy", "Antigravity has %d%% of its week left and %d%% is kept for you, so no agent ran." % (left, low), held[1] if held else "")
        self.store.set("blocked:agy", "")
        if held:
            raise Spent(*held)
        self.quota_at = now()

    def need_claude(self, model):
        """Stops the work when Claude is signed out or too little of its week is left."""
        why, low = claude.signed_in(), setting(self.store, "claude_min_quota")
        left = None if why else read_claude(self.store)
        if left is not None and left < low:
            why = "Claude has %d%% of its week left and %d%% is kept for you. Choose Antigravity for this, or lower the limit in Settings." % (left, low)
        if why:
            raise claude.SignIn(why)
        held = spent(self.store, model) if left is not None else None
        if held:
            raise Spent(*held)

    def ran_out(self, store, model, error):
        """After a failed job: raises Spent when the real reason is a limit, so it is not counted as a failure."""
        try:
            if is_claude(model):
                read_claude(store)
            else:
                left = agy.weekly_quota()
                if left is not None and agy.limits:
                    store.set("quota", left)
                    store.set("limits:agy", json.dumps(agy.limits))
                    store.set("quota_at", now().isoformat())
        except agy.SignIn:
            return
        held = spent(store, model)
        if not held and re.search(r"(?i)quota|exhausted|rate.?limit|(usage|session|weekly|your) limit|limit reached", str(error)):
            # The reading does not show it yet. Noted as used up for an hour, or until the next reading.
            who = "claude" if is_claude(model) else "agy"
            store.set("limits:" + who, json.dumps(json.loads(store.get("limits:" + who) or "[]") + [["Short limit", 0, ""]]))
            store.set("quota_at:claude" if who == "claude" else "quota_at", now().isoformat())
            held = spent(store, model)
        if held:
            raise Spent(*held)

    def block(self, who, why, until=""):
        self.store.set("blocked:" + who, why)
        self.store.set("blocked_until:" + who, (now() + datetime.timedelta(hours=1)).isoformat())
        raise Spent(why, until) if until else Pause(why)

    def ask(self, agent, p, parts, schema, cwd, division="", minutes=15, model=""):
        """One logged thinking job, retried once when the answer comes back empty or broken."""
        text = "\n\n".join(parts)
        for attempt in (1, 2):
            st = Store(path("state.db"))  # scans run in threads; sqlite connections do not cross them
            model = model or setting(st, "model_" + ("retro" if agent == "shared" else agent))
            eng, run = ("claude", claude.run) if is_claude(model) else ("agy", agy.run)
            start, job = now(), Job(st, agent, p["slug"] if p else "", division=division, model=model)
            try:
                ans, info = run(text, model, cwd, schema=schema, minutes=minutes, on_step=job.step)
                job.end(True)
                st.log(agent, True, p["slug"] if p else "", eng, division, model, info["tokens"], info["secs"])
                return ans
            except (agy.SignIn, claude.SignIn) as e:
                raise Pause(str(e))
            except (agy.AgyError, claude.ClaudeError) as e:
                st.log(agent, False, p["slug"] if p else "", eng, division, model, secs=(now() - start).seconds, error=safe.scrub(str(e)))
                self.ran_out(st, model, e)
                if attempt == 2:
                    raise
                text += "\n\nYour previous attempt ended without an answer (%s). Do not repeat what caused it." % safe.scrub(str(e))
            finally:
                if st.one("SELECT 1 FROM jobs WHERE id=? AND ended=''", job.id):
                    job.end(False)
                st.close()

    # --- what every agent is told
    def job(self, agent, remarks="", **values):
        text = "# Your job\n" + agy.prompt(agent, **values)
        remark = self.store.remark(remarks or agent)
        return text + ("\n\n# The founder's remarks for you\n" + remark if remark else "")

    def view(self, p, tree=None, name="view"):
        """A copy of the project that is safe to show a model."""
        tree, dest = tree or github.folder(p, "repo"), github.folder(p, name)
        withheld = safe.make_view(tree, github.tracked(tree), dest)
        if name == "view":
            self.store.set_project(p["slug"], withheld=json.dumps(sorted("%s: %s" % x for x in withheld.items() if x[1] not in ("not code", "binary"))))
        return dest

    def context(self, p, brain=True):
        f = lambda n: read(github.folder(p, n))
        parts = [agy.prompt("common", name=p["name"], about=p["about"] or "See its README and code.")]
        for title, body in (("What the founder told all agents", read(path("notes.md"))), ("The founder's rules for this project", f("founder.md")), ("What we know about the product", f("brain.md") if brain else ""),
                            ("Lessons for this project", f("lessons.md")), ("Lessons that hold for all projects", read(path("shared.md")))):
            if body.strip():
                parts.append("# %s\n%s" % (title, body))
        parts.append("# Measurements\n" + self.measurements(p))
        return parts

    def measurements(self, p):
        s = self.store.snapshot(p["slug"])
        if not s:
            return "No measurements yet."
        d = {k: v for k, v in s["detail"].items() if k != "views_by_id"}
        old = self.store.snapshot(p["slug"], 7)
        return "Measured %s:\n%s\n\nA week or more earlier: %s\n\nWhat the numbers mean:\n%s\n\nDetail:\n%s" % (
            s["day"], json.dumps(s["metrics"]), json.dumps(old["metrics"]) if old else "unknown, no history yet",
            json.dumps({k: sense.meaning(p, k) for k in s["metrics"]}), safe.scrub(json.dumps(d, ensure_ascii=False)))

    def considered(self, p):
        out = []
        for i in self.store.ideas(project=p["slug"]):
            why = i["reason"] or (i["critic"] if i["status"] == "killed" else "")
            out.append("- #%d [%s] %s%s" % (i["id"], i["status"], i["title"], ": " + why[:200] if why else ""))
        return "# Already considered\n" + ("\n".join(out[-150:]) or "Nothing yet.")

    # --- the steps of one review. Each can run again safely if it was interrupted.
    def do_update(self, p, r):
        bad = github.update(p)
        if bad:
            self.store.log("fetch packages", False, p["slug"], error="; ".join(bad))

    def do_measure(self, p, r):
        metrics, detail = sense.snapshot(p, self.store)
        self.store.add_snapshot(p["slug"], metrics, detail)
        errs = detail["sensor_errors"]
        self.store.log("measure", not errs, p["slug"], error="; ".join(errs))

    def do_learn(self, p, r):
        """Only when there is something new to learn from."""
        done = self.store.ideas("rejected", "expired", *ACCEPTED, project=p["slug"])
        mark = json.dumps(sorted((i["id"], i["status"], i["reason"], i["outcome"]) for i in done))
        if not done or mark == self.store.get("learned:" + p["slug"]):
            return
        self.need_agy()
        facts = [{k: i[k] for k in ("title", "division", "status", "reason", "metric", "expected", "outcome")} for i in done]
        ans = self.ask("retro", p, [agy.prompt("common", name=p["name"], about=p["about"]), "# The founder's rules for this project\n" + read(github.folder(p, "founder.md")),
                                    "# Current lessons\n" + read(github.folder(p, "lessons.md"), "None."),
                                    "# Decisions and results\n" + json.dumps(facts, ensure_ascii=False, indent=1), self.job("retro")],
                       obj(markdown=TEXT), self.view(p))
        self.rewrite(github.folder(p, "lessons.md"), github.folder(p, "history"), ans["markdown"])
        self.store.set("learned:" + p["slug"], mark)
        self.share_lessons()

    def rewrite(self, file, history, text):
        if read(file):
            save(os.path.join(history, "%s-%s" % (now().strftime("%Y-%m-%d-%H%M"), os.path.basename(file))), read(file))
        save(file, plain_markdown(text))

    def share_lessons(self):
        all_ = {p["name"]: read(github.folder(p, "lessons.md")) for p in self.store.projects() if p["send_ok"]}
        all_ = {k: v for k, v in all_.items() if v.strip()}
        if len(all_) < 2:
            return
        empty = path("empty")
        os.makedirs(empty, exist_ok=True)
        ans = self.ask("shared", None, ["# Lessons per project\n" + json.dumps(all_, ensure_ascii=False, indent=1),
                                        "# Current shared lessons\n" + read(path("shared.md"), "None."), self.job("shared")], obj(markdown=TEXT), empty)
        self.rewrite(path("shared.md"), path("history"), ans["markdown"])

    def do_understand(self, p, r):
        s = self.store.snapshot(p["slug"])
        head = s["detail"].get("head", "") if s else ""
        if head and head == self.store.get("brain:" + p["slug"]) and read(github.folder(p, "brain.md")):
            return
        self.need_agy()
        ans = self.ask("brain", p, self.context(p, brain=False) + ["# What we knew before\n" + read(github.folder(p, "brain.md"), "Nothing."), self.job("brain")],
                       obj(markdown=TEXT), self.view(p))
        self.rewrite(github.folder(p, "brain.md"), github.folder(p, "history"), ans["markdown"])
        self.store.set("brain:" + p["slug"], head)

    def do_scan(self, p, r):
        if len(self.store.ideas("proposed", project=p["slug"])) >= MAX_WAITING:
            self.store.write("UPDATE reviews SET note=? WHERE id=?", "No new scan: %d ideas are still waiting for your decision." % MAX_WAITING, r["id"])
            return
        # A scan that was interrupted after saving its ideas is not repeated.
        if self.store.one("SELECT 1 FROM ideas WHERE project=? AND status='new' AND created>=?", p["slug"], r["started"]):
            return
        self.need_agy()
        names = UPNOTES_DIVISIONS if p["slug"] == "upnotes" else DIVISIONS
        metrics = sense.allowed(p, self.store.snapshot(p["slug"]))
        idea = obj(title=TEXT, kind={"type": "string", "enum": ["code", "people"]}, problem=TEXT, evidence=TEXT, proposal=TEXT, source=TEXT,
                   metric={"type": "string", "enum": metrics}, expected=TEXT, steps={"type": "array", "items": TEXT, "maxItems": 10})
        ctx, seen, cwd = self.context(p), self.considered(p), self.view(p)
        chosen = self.store.pick_divisions(p["slug"], list(names), SCANS_PER_REVIEW)
        work = {d: ctx + [seen, self.job("scan", division=d, focus=names[d]), "Allowed measurements:\n" + "\n".join(
            "- %s: %s" % (m, sense.meaning(p, m)) for m in metrics)] for d in chosen}
        with cf.ThreadPoolExecutor(2) as ex:
            jobs = {d: ex.submit(self.ask, "scan", p, work[d], obj(ideas={"type": "array", "maxItems": 3, "items": idea}), cwd, d) for d in chosen}
        failed = [j.exception() for j in jobs.values() if j.exception()]
        if len(failed) == len(jobs):
            raise failed[0]
        for d, j in jobs.items():
            for x in [] if j.exception() else j.result()["ideas"][:3]:
                if x.get("metric") in metrics:
                    self.store.add_idea(p["slug"], d, x)

    def do_challenge(self, p, r):
        new = self.store.ideas("new", project=p["slug"])
        if not new:
            return
        self.need_agy()
        if setting(self.store, "model_critic") == setting(self.store, "model_scan"):
            raise RuntimeError("The model that challenges ideas must differ from the one that finds them. Change it in Settings.")
        listing = [{k: i[k] for k in ("id", "division", "kind", "title", "problem", "evidence", "proposal", "source", "metric", "expected", "steps")} for i in new]
        verdict = obj(id={"type": "integer"}, verdict={"type": "string", "enum": ["keep", "kill"]}, check=TEXT, sharper=TEXT, impact=SCORE, confidence=SCORE, effort=SCORE)
        ans = self.ask("critic", p, self.context(p) + [self.considered(p), "# Ideas to judge\n" + json.dumps(listing, ensure_ascii=False, indent=1), self.job("critic")],
                       obj(verdicts={"type": "array", "items": verdict}, note=TEXT), self.view(p))
        ids = {i["id"] for i in new}
        # Ideas left unjudged stay "new" and go to the next critic.
        self.store.judge({v["id"]: v for v in ans["verdicts"] if v["id"] in ids}, setting(self.store, "ideas_per_project"))
        self.store.write("UPDATE reviews SET note=? WHERE id=?", ans["note"], r["id"])

    def do_explain(self, p, r=None):
        """Plain words for the founder. An idea without them is still shown, so a failure here does not hold up the review."""
        ideas = [i for i in self.store.ideas("proposed", "approved", project=p["slug"]) if not i["gain"]]
        if not ideas:
            return
        self.reword(p, ideas)

    def plainly(self, agent, p, parts, schema, limits):
        """An answer in the founder's words. Sent back once when it is too long or too technical."""
        empty = path("empty")  # nothing to read there: these agents only rewrite
        os.makedirs(empty, exist_ok=True)
        ans = self.ask(agent, p, parts, schema, empty, minutes=5)
        bad = wordy(ans, limits)
        if bad:
            try:
                new = self.ask(agent, p, parts + ["# Your last answer\n" + json.dumps(ans, ensure_ascii=False), "Give the whole answer again with these put right, and change nothing else:\n" + "\n".join("- " + x for x in bad[:20])], schema, empty, minutes=5)
                ans = new if len(wordy(new, limits)) <= len(bad) else ans
            except (agy.AgyError, claude.ClaudeError):
                pass  # a long answer is better than none
        return ans

    def reword(self, p, ideas):
        self.need_agy()
        listing = [{k: i[k] for k in ("id", "kind", "title", "problem", "evidence", "proposal", "sharper", "critic", "expected")} for i in ideas]
        words = obj(id={"type": "integer"}, pitch=TEXT, gain=TEXT, today=TEXT, plan=TEXT, doubt=TEXT)
        try:
            ans = self.plainly("explain", p, ["The product is %s. About it: %s" % (p["name"], p["about"] or "unknown"), self.job("explain"),
                                          "# Ideas\n" + json.dumps(listing, ensure_ascii=False, indent=1)], obj(ideas={"type": "array", "items": words}), {"pitch": 9, "today": 28, "gain": 14, "plan": 14, "doubt": 14})
            ids = {i["id"] for i in ideas}
            for x in ans["ideas"]:
                if x["id"] in ids and x["gain"].strip():
                    self.store.update(x["id"], pitch=x["pitch"].strip(), gain=x["gain"].strip(), cost=x["today"].strip(), plan=x["plan"].strip(), doubt=x["doubt"].strip())
        except Pause:
            raise
        except Exception as e:
            self.trouble("explain", e, p["slug"])

    def tell(self, i):
        """A finished build in the founder's words. The page falls back on the reviewer's own words, so a failure here costs nothing."""
        p, found = self.store.project(i["project"]), json.loads(i["found"])
        if i["status"] not in ("built", "build_failed") or not p["send_ok"]:
            return
        one = obj(n={"type": "integer"}, title=TEXT, when=TEXT, level={"type": "string", "enum": ["fix", "rare", "small"]})
        about = {k: i[k] for k in ("status", "title", "pitch", "cost", "gain", "build_note")}
        try:
            self.need_agy()
            ans = self.plainly("explain", p, ["The product is %s. About it: %s" % (p["name"], p["about"] or "unknown"), self.job("tell", remarks="explain"),
                                              "# The change\n" + json.dumps(about, ensure_ascii=False, indent=1), "# Problems the reviewer found\n" + ("\n".join("%d. %s" % (n, x) for n, x in enumerate(found, 1)) or "None.")],
                               obj(done=TEXT, **{"try": {"type": "array", "items": TEXT}, "problems": {"type": "array", "items": one}}), {"done": 16, "try": 14, "title": 7, "when": 24})
            # Kept under the reviewer's exact words: when the list changes, no problem can get another one's text.
            told = {"note": i["build_note"], "done": ans["done"].strip(), "try": ans["try"][:3],
                    "problems": {found[x["n"] - 1]: {k: x[k].strip() for k in ("title", "when", "level")} for x in ans["problems"] if 0 < x["n"] <= len(found)}}
            self.store.update(i["id"], told=json.dumps(told))
        except Pause:
            raise
        except Exception as e:
            self.trouble("explain", e, p["slug"])

    def explain_all(self, again=False):
        """Plain words for everything still open. again: also for what already has them."""
        for p in self.store.projects():
            ideas = [i for i in self.store.ideas("proposed", "approved", "built", "build_failed", project=p["slug"]) if again or not i["gain"]]
            if p["send_ok"] and ideas:
                self.reword(p, ideas)
        for i in self.store.ideas("built", "build_failed"):
            if not done_before(i) and (again or not i["told"]):
                self.tell(i)

    def tell_builds(self):
        """Builds that finished while Antigravity was used up get their plain words later. One try an hour."""
        if self.store.get("told_at") > ago(hours=1):
            return
        for i in self.store.ideas("built", "build_failed"):
            if json.loads(i["told"] or "{}").get("note") != i["build_note"] and not done_before(i):
                self.store.set("told_at", now().isoformat())
                self.checkpoint()
                self.tell(i)

    # --- what the conversations are told. Nothing here acts: every action waits for a button the founder presses.
    def talk_text(self, i, can, first):
        """The next message for the session about one idea. Only a fresh session is told everything."""
        said, last = self.store.talk(i["id"]), lambda m: safe.scrub(m["text"])
        standing = {"status": i["status"], "notes_recorded_so_far": i["reason"]}
        if i["status"] == "approved" and i["build"]:
            standing["sent_to_the_builder_and_not_finished_yet"] = [x for x in json.loads(i["build"]).get("fails", [])]
        buttons = agy.prompt("button", offers="\n".join("- %s: %s" % (k, v[1]) for k, v in can.items()))
        if not first:
            return "Where the idea stands now: %s\n\n%s\n\nThe founder says:\n%s" % (json.dumps(standing, ensure_ascii=False), buttons, last(said[-1]))
        p = self.store.project(i["project"])
        about = {k: i[k] for k in ("id", "kind", "title", "pitch", "gain", "cost", "plan", "doubt", "problem", "evidence", "proposal", "sharper", "critic", "expected", "impact", "confidence", "effort", "outcome") if i[k]}
        about.update(standing, steps=json.loads(i["steps"]), reviewer_found=json.loads(i["found"]))
        if i["build_note"]:
            about["builder_last_said"] = i["build_note"]  # newer than the reviewer's list: what it fixed must not be called open
        parts = self.context(p) + ["# The idea\n" + json.dumps(about, ensure_ascii=False, indent=1)]
        diff = read(github.folder(p, "diffs", "idea-%d.diff" % i["id"])) if i["branch"] else ""
        if diff:
            parts.append("# The finished change, not live yet\n" + safe.scrub(diff[:60000]))
        return "\n\n".join(parts + [self.job("talk"), buttons, self.transcript(said)])

    def transcript(self, said):
        lines = ["%s: %s%s" % ("Founder" if m["who"] == "you" else "You", safe.scrub(m["text"]), " [the founder pressed: %s]" % m["used"] if m["used"] else "") for m in said[-20:] if m["who"] != "error"]
        return "# The conversation so far. Answer the last message\n" + "\n\n".join(lines)

    def desk_text(self, can, first):
        s, said = self.store, self.store.talk(0)
        ok = {p["slug"]: p for p in s.projects() if p["send_ok"]}
        short = lambda i: {"number": i["id"], "project": ok[i["project"]]["name"], "what": i["pitch"] or i["title"], "gain": i["gain"], "catch": i["doubt"], "status": i["status"],
                           "who": builder(s, i) if i["kind"] == "code" else "people", "impact": i["impact"], "confidence": i["confidence"], "effort": i["effort"], "notes": i["reason"], "outcome": i["outcome"]}
        desk = {"today": now().strftime("%A %d %B %Y, %H:%M"), "ideas": [short(i) for i in s.ideas("proposed", "approved", "built", "build_failed", "shipped", "measured") if i["project"] in ok],
                "the_founders_own_list": [x["text"] for x in s.todos()], "checklist_steps_open": [x["text"] for i in s.ideas("approved") if i["kind"] == "people" and i["project"] in ok for x in json.loads(i["steps"]) if not x["done"]],
                "builds_today": "%d of %d" % (self.builds_today(), setting(s, "builds_per_day")), "build_order": [i["id"] for i in build_queue(s)], "next_reviews": [ok[x]["name"] for x in due(s) if x in ok], "new_reviews_on_hold": on_hold(s) or "no",
                "working_now": ["%s on %s" % (j["agent"], j["project"]) for j in s.working() if j["agent"] != "talk"], "background_work": why_wait(s) or "may run now",
                "private_projects_waiting_for_permission": sum(1 for p in s.projects() if not p["send_ok"])}
        buttons = agy.prompt("button", offers="\n".join("- %s: %s" % (k, v[1]) for k, v in can.items()))
        state = "# The desk right now\n" + json.dumps(desk, ensure_ascii=False, indent=1)
        if not first:
            return "%s\n\n%s\n\nThe founder says:\n%s" % (state, buttons, safe.scrub(said[-1]["text"]))
        projects = []
        for slug, p in ok.items():
            snap, r = s.snapshot(slug), s.one("SELECT note FROM reviews WHERE project=? AND note!='' ORDER BY id DESC", slug)
            projects.append("## %s\n%s\nReviewed: %s\nMeasured: %s\nLast review said: %s" % (p["name"], p["about"] or "", p["reviewed"] or "not yet", json.dumps(snap["metrics"]) if snap else "not yet", r["note"] if r else "nothing yet"))
        return "\n\n".join(["# Projects\n" + "\n\n".join(projects), "# What the founder told all agents\n" + read(path("notes.md"), "Nothing."), state, self.job("desk"), buttons, self.transcript(said)])

    def review(self, r):
        p = self.store.project(r["project"])
        done = json.loads(r["done"])
        for step in STEPS:
            if step in done:
                continue
            self.checkpoint()
            self.say("Reviewing %s, step %d of %d" % (p["name"], STEPS.index(step) + 1, len(STEPS)))
            try:
                getattr(self, "do_" + step)(p, r)
            except Pause:
                raise
            except Exception as e:
                return self.review_failed(r, step, e)
            done.append(step)
            self.store.write("UPDATE reviews SET done=?,error='' WHERE id=?", json.dumps(done), r["id"])
        self.store.write("UPDATE reviews SET status='done',finished=? WHERE id=?", now().isoformat(), r["id"])
        self.store.set_project(p["slug"], reviewed=now().isoformat())
        shutil.rmtree(github.folder(p, "view"), ignore_errors=True)
        n = self.store.one("SELECT COUNT(*) n FROM ideas WHERE project=? AND status='proposed' AND created>=?", p["slug"], r["started"])["n"]
        if n:
            self.store.set("news", "1")
        self.notify("%s reviewed: %s" % (p["name"], "%d to decide" % n if n else "nothing worth your time"))

    def review_failed(self, r, step, e):
        """Three tries a few hours apart, then this project waits a week like any other."""
        self.trouble(step, e, r["project"])
        tries = r["tries"] + 1
        self.store.write("UPDATE reviews SET tries=?,error=?,next_try=?,status=? WHERE id=?", tries, "%s: %s" % (step, safe.scrub(str(e))[:300]),
                         (now() + datetime.timedelta(hours=4)).isoformat(), "failed" if tries >= 3 else "open", r["id"])
        if tries >= 3:
            self.store.set_project(r["project"], reviewed=now().isoformat())

    def trouble(self, job, e, project=""):
        print("FAILED", project, job, "".join(traceback.format_exception(type(e), e, e.__traceback__)), file=sys.stderr, flush=True)
        if not isinstance(e, (agy.AgyError, claude.ClaudeError)):  # those are logged where they happen
            self.store.log(job, False, project, error=safe.scrub(str(e)))

    def say(self, text):
        self.store.set("doing", text)
        print(now().isoformat(), text, flush=True)

    def notify(self, text):
        script = 'on run a\ndisplay notification (item 1 of a) with title "CoFounder"\nend run'
        try:
            subprocess.run(["/usr/bin/osascript", "-e", script, text], stdin=subprocess.DEVNULL, capture_output=True, timeout=15)
        except (OSError, subprocess.TimeoutExpired):
            pass

    # --- building an accepted idea. `build` holds where it got to, so it can stop between phases.
    def builds_today(self):
        return self.store.one("SELECT COUNT(DISTINCT division) n FROM runs WHERE job='build' AND at>=?", now().date().isoformat())["n"]

    def next_build(self):
        for i in build_queue(self.store):
            state = json.loads(i["build"] or "{}")
            if state.get("next_try", "") > now().isoformat() or stuck(self.store, i) or self.store.get("resume:%d" % i["id"]):
                continue
            if self.may_build(i):
                return i
        return None

    def build_rushed(self):
        """Builds everything you asked for, one after another, also what you press meanwhile. Stop, or an empty quota, clears the line."""
        try:
            while rushed(self.store):
                i = self.store.idea(rushed(self.store)[0])
                self.store.set("rush:%d" % i["id"], "")
                if i["status"] == "approved" and i["kind"] == "code" and self.store.project(i["project"])["send_ok"]:
                    try:
                        held = stuck(self.store, i)
                        if held:
                            raise Spent(*held)
                        self.build(i)
                    except Spent as e:  # you asked for it, so it carries on by itself when the limit is full again
                        self.store.set("resume:%d" % i["id"], e.until)
                        print(now().isoformat(), "#%d waits until %s:" % (i["id"], e.until), e, flush=True)
                        self.notify("%s. Choose: go on with another model, or it continues at %s" % (e, clock(e.until)))
        except Pause:
            for n in rushed(self.store):
                self.store.set("rush:%d" % n, "")
            raise

    def may_build(self, i):
        """Work already under way may finish. Anything that starts a builder anew counts against the day's limit."""
        started = json.loads(i["build"] or "{}").get("phase", "prepare") != "prepare"
        return started or self.builds_today() < setting(self.store, "builds_per_day")

    def fix(self, i, chosen):
        """Queues the reviewer's findings that the founder ticked, and only those."""
        found = json.loads(i["found"])
        was = github.git("rev-parse", i["branch"], cwd=github.folder(self.store.project(i["project"]), "repo"))
        state = {"phase": "prepare", "round": 1, "fails": [found[n] for n in chosen], "left": [x for n, x in enumerate(found) if n not in chosen],
                 "was": was, "old_note": i["build_note"], "summary": "", "tries": 0}
        return self.store.move(i["id"], ("built",), status="approved", build=json.dumps(state))

    def build(self, i):
        p = self.store.project(i["project"])
        tree, copy = github.folder(p, "builds", "idea-%d" % i["id"]), github.folder(p, "builds", "copy-%d" % i["id"])
        branch = "cofounder/idea-%d" % i["id"]
        s = json.loads(i["build"] or "{}") or {"phase": "prepare", "round": 1, "fails": [], "summary": "", "tries": 0}
        try:
            while s["phase"] != "done":
                self.checkpoint()
                if (self.store.idea(i["id"]) or {}).get("status") != "approved":
                    return self.drop_build(p, tree, copy)  # you changed your mind while it was being built
                self.say("Building #%d %s: %s" % (i["id"], i["pitch"] or i["title"], PHASES[s["phase"]]))
                getattr(self, "build_" + s["phase"])(p, i, s, tree, copy, branch)
                self.store.update(i["id"], build=json.dumps(s))
        except Spent as e:
            s["next_try"] = e.until
            self.store.update(i["id"], build=json.dumps(s))
            raise
        except Pause:
            raise
        except (claude.SignIn, agy.SignIn) as e:
            self.store.set("blocked:" + ("claude" if isinstance(e, claude.SignIn) else "agy"), str(e))
            s["next_try"] = (now() + datetime.timedelta(hours=1)).isoformat()
            self.store.update(i["id"], build=json.dumps(s))
            held = stuck(self.store, i)
            raise Spent(str(e), held[1]) if held else Pause(str(e))
        except Exception as e:
            self.trouble("build", e, p["slug"])
            s["tries"] += 1
            s["next_try"] = (now() + datetime.timedelta(hours=4)).isoformat()
            self.store.update(i["id"], build=json.dumps(s))
            if s["tries"] < 3:
                return
            s.update(ok=False, note="Stopped after three errors. The last one: " + safe.scrub(str(e))[:500])
        found = s.get("found", [])
        if self.store.get("model:%d" % i["id"]):  # the switch was for this build only
            for k in ("model", "builder"):
                self.store.set("%s:%d" % (k, i["id"]), "")
        if s["ok"] or not s.get("was"):
            self.store.move(i["id"], ("approved",), status="built" if s["ok"] else "build_failed", branch=branch if s["ok"] else "", build_note=s["note"], build="", found=json.dumps(found))
        self.drop_build(p, tree, copy)
        if s.get("was") and not s["ok"]:  # a failed fix must not cost the build it started from
            github.git("branch", "-f", branch, s["was"], cwd=github.folder(p, "repo"))
            self.store.move(i["id"], ("approved",), status="built", branch=branch, build="", build_note="The fixes you chose did not work out, so this is still the earlier build. %s\n\n%s" % (s["note"], s["old_note"]))
        elif not s["ok"]:
            sh(["git", "branch", "-D", branch], github.folder(p, "repo"))
        self.store.set("news", "1")
        try:
            done = self.store.idea(i["id"])
            if not done_before(done):
                self.say("Writing up #%d in plain words" % i["id"])
                self.tell(done)
        except Pause:
            pass  # the build is finished either way, and tell_builds tries again
        self.notify("#%d %s" % (i["id"], "looks already done. Check it and confirm" if s["note"].startswith("ALREADY DONE") else "could not be built" if not s["ok"] and not s.get("was") else "is built. The reviewer found %d problem%s for you to decide on" % (len(found), "" if len(found) == 1 else "s") if found else "is built and ready for you to review"))

    def drop_build(self, p, tree, copy):
        shutil.rmtree(copy, ignore_errors=True)
        shutil.rmtree(tree, ignore_errors=True)
        github.git("worktree", "prune", cwd=github.folder(p, "repo"))

    def build_prepare(self, p, i, s, tree, copy, branch):
        self.reviewer(i)  # no point in writing code nobody can review
        self.ready_to_write(i)
        github.update(p)
        self.drop_build(p, tree, copy)
        os.makedirs(os.path.dirname(tree), exist_ok=True)
        repo = github.folder(p, "repo")
        github.git("worktree", "add", "-q", "--force", "-B", branch, tree, s.get("was") or "origin/" + p["branch"], cwd=repo)
        if s.get("was"):  # keep the earlier change as uncommitted work, so every limit applies to the whole of it
            github.git("reset", "-q", "--mixed", github.git("merge-base", s["was"], "origin/" + p["branch"], cwd=repo), cwd=tree)
        checks.share_dependencies(github.folder(p, "repo"), tree)
        masks, files = {}, github.tracked(tree)
        withheld = safe.make_view(tree, files, copy, masks)
        s.update(base=github.git("rev-parse", "HEAD", cwd=tree), withheld=withheld, masks=masks, files=safe.files_in(copy), phase="write")

    def reviewer(self, i):
        """The model that reviews this build. Claude steps in only when Antigravity is used up and you switched this build to Claude."""
        try:
            self.need_agy()
            return setting(self.store, "model_review")
        except Spent:
            if not (self.store.get("model:%d" % i["id"]) and is_claude(writer(self.store, i))):
                raise
        model = second(writer(self.store, i))
        self.need_claude(model)
        return model

    def ready_to_write(self, i):
        if builder(self.store, i) == "Claude":
            self.need_claude(writer(self.store, i))
        elif setting(self.store, "model_build_agy") == setting(self.store, "model_review"):
            raise agy.SignIn("The model that builds must differ from the one that reviews. Change one of them in Settings.")
        self.store.set("blocked:claude", "")

    def elsewhere(self, p):
        """What unfinished branches of this project are about, so nothing is built twice."""
        repo, out = github.folder(p, "repo"), []
        for b in github.git("for-each-ref", "--sort=-committerdate", "--count=9", "--no-merged", "origin/" + p["branch"], "--format=%(refname:short)", "refs/remotes/origin", cwd=repo).split():
            said = github.git("log", "--no-merges", "-5", "--format=- %s", "origin/%s..%s" % (p["branch"], b), cwd=repo)
            if said:
                out.append("%s\n%s" % (b, said))
        return safe.scrub("\n".join(out)[:4000])

    def write_code(self, who, text, model, copy, step):
        """(summary, info) from either builder. Both get the same words and may change only the files in copy."""
        if who == "Claude":
            return claude.run(text, model, copy, on_step=step)
        ans, info = agy.run(text, model, copy, obj(summary=TEXT), minutes=25, on_step=step, write=True)
        return re.sub(r"\[([^\]\n]+)\]\(file://[^)\s]*\)", r"\1", ans["summary"]), info  # its links point into a copy that is gone by then

    def build_write(self, p, i, s, tree, copy, branch):
        note = "# The founder's notes on this idea\n" + i["reason"] if i["reason"] else ""
        spec = "# Accepted idea\n" + idea_text(p, i)
        parts = [agy.prompt("common", name=p["name"], about=p["about"] or "See its README and code."),
                 "# What the founder told all agents\n" + read(path("notes.md"), "Nothing."),
                 "# The founder's rules for this project\n" + read(github.folder(p, "founder.md"), "None."),
                 "# What we know about the product\n" + read(github.folder(p, "brain.md"), "Nothing yet."), spec, note,
                 self.job("build", max_lines=MAX_CHANGED_LINES)]
        if not s["fails"]:
            others = self.elsewhere(p)
            parts.append("# Unfinished work on other branches of this project, by title only\n" + others if others else "")
        if s["fails"]:
            parts.append("# Your earlier attempt is already in the files, but it is not ready\nFix these problems and change nothing else. If you notice other problems, leave them and name them in your summary:\n\n" + "\n\n".join(s["fails"]))
        who = builder(self.store, i)
        model = writer(self.store, i)
        eng = "claude" if who == "Claude" else "agy"
        job = Job(self.store, "build", p["slug"], i["id"], model=model)
        try:
            s["summary"], info = self.write_code(who, "\n\n".join(x for x in parts if x), model, copy, job.step)
            job.end(True)
            self.store.log("build", True, p["slug"], eng, str(i["id"]), model, info["tokens"], info["secs"])
        except (claude.SignIn, agy.SignIn):
            raise
        except (claude.ClaudeError, agy.AgyError) as e:
            self.store.log("build", False, p["slug"], eng, str(i["id"]), model, error=safe.scrub(str(e)))
            self.ran_out(self.store, model, e)
            raise
        finally:
            self.store.write("UPDATE jobs SET ended=? WHERE id=? AND ended=''", now().isoformat(), job.id)
        s["phase"] = "check"

    def build_check(self, p, i, s, tree, copy, branch):
        try:
            safe.take_back(copy, tree, s["files"], s["withheld"], s["masks"])
            s["files"] = sorted(set(s["files"]) | set(safe.files_in(copy)))  # so a file made now can be removed in a later round
            fails = policy(tree)
            if fails == [UNCHANGED] and s["summary"].strip().startswith("ALREADY DONE"):
                return s.update(ok=False, note=s["summary"].strip(), phase="done")
        except safe.Refused as e:
            fails = [str(e)]
        s["unchecked"] = []
        if not fails:
            before = sense.main_checks(p) if s["base"] == github.git("rev-parse", "origin/" + p["branch"], cwd=github.folder(p, "repo")) else {}
            for name, out in checks.run(tree, github.folder(p)).items():
                if out and before.get(name):
                    s["unchecked"].append(name)  # it already failed without this change, so it proves nothing
                elif out:
                    fails.append("%s fails:\n%s" % (name, safe.scrub(out[-3000:])))
        self.after_gate(s, fails, "review")

    def build_review(self, p, i, s, tree, copy, branch):
        model = self.reviewer(i)
        diff = self.safe_diff(p, tree, s)
        ans = self.ask("review", p, [agy.prompt("common", name=p["name"], about=p["about"]), "# The founder's rules for this project\n" + read(github.folder(p, "founder.md"), "None."),
                                     "# Idea\n" + idea_text(p, i),
                                     "# Already known. Do not list these again\n" + "\n".join("%d. %s" % x for x in enumerate(s["left"], 1)) if s.get("left") else "", "# Diff\n" + diff[:150000], self.job("review")],
                       obj(approve={"type": "boolean"}, problems={"type": "array", "items": TEXT}, gone={"type": "array", "items": {"type": "integer"}}), copy, "", model=model)
        # The builder does not act on these by itself. The founder ticks the ones worth fixing.
        s["found"] = [x for n, x in enumerate(s.get("left", []), 1) if n not in ans.get("gone", [])] + ([] if ans["approve"] else ans["problems"] or ["The reviewer did not approve and gave no reason."])
        s["phase"] = "commit"

    def safe_diff(self, p, tree, s):
        github.git("add", "-A", "-N", ".", cwd=tree)
        return safe.mask(github.git("diff", "--no-ext-diff", "--no-textconv", cwd=tree), dict(s["masks"]))

    def after_gate(self, s, fails, next_phase):
        s["fails"] = fails
        if not fails:
            s["phase"] = next_phase
        elif s["round"] >= 3:
            s.update(ok=False, note="Stopped after three attempts.\n\n" + "\n\n".join(fails)[-3000:], phase="done")
        else:
            s["round"] += 1
            s["phase"] = "write"

    def build_commit(self, p, i, s, tree, copy, branch):
        github.git("add", "-A", cwd=tree)
        # Some repositories are public: the message says what changed, never the finding behind it.
        github.git("commit", "-q", "--no-verify", "-m", "%s\n\nCoFounder-Idea: %d" % (i["title"], i["id"]), cwd=tree)
        save(github.folder(p, "diffs", "idea-%d.diff" % i["id"]), github.git("show", "--format=", "--stat", "-p", "HEAD", cwd=tree))
        note = s["summary"]
        ran = [n for n, _, _ in checks.jobs(tree, github.folder(p, "venv")) if n not in s["unchecked"]]
        note += "\n\nChecks that passed: " + (", ".join(ran) or "none; this project has no checks that run here")
        if s["unchecked"]:
            note += "\nNot proven, because they already fail without this change: " + ", ".join(s["unchecked"])
        s.update(ok=True, note=note, phase="done")

    # --- once a day, without AI
    def housekeeping(self):
        if self.store.get("housekept") == now().date().isoformat():
            return
        self.say("Looking for projects and results")
        try:
            github.discover(self.store)
        except Exception as e:
            self.trouble("find projects", e)
        limit = ago(days=EXPIRE_DAYS)
        self.store.write("UPDATE ideas SET status='expired',reason=? WHERE status='proposed' AND created<?", "no decision in %d days" % EXPIRE_DAYS, limit)
        for p in self.store.projects():
            if self.store.ideas("approved", "built", "shipped", project=p["slug"]):
                self.checkpoint()
                try:
                    self.results(p)
                except Exception as e:
                    self.trouble("results", e, p["slug"])
        self.store.set("housekept", now().date().isoformat())

    def results(self, p):
        """Notices ideas that reached the main branch, and measures them 14 days later."""
        github.update(p)
        log = github.git("log", "-500", "--format=%B", "origin/" + p["branch"], cwd=github.folder(p, "repo"))
        for n in {int(x) for x in re.findall(r"^\s*(?:CoFounder|Engine)-Idea: (\d+)\s*$", log, re.M)}:
            i = self.store.idea(n)
            if i and i["project"] == p["slug"] and i["status"] in ("approved", "built", "build_failed"):
                self.ship(i)
        ready = [i for i in self.store.ideas("shipped", project=p["slug"]) if age(i) >= MEASURE_AFTER_DAYS]
        if not ready:
            return
        metrics, detail = sense.snapshot(p, self.store)
        self.store.add_snapshot(p["slug"], metrics, detail)
        for i in ready:
            after = metrics.get(i["metric"])
            if after is None and i["metric"] != sense.BY_HAND and age(i) < MEASURE_AFTER_DAYS + 7:
                continue  # the sensor may only be having a bad day
            self.store.update(i["id"], status="measured", outcome=sense.outcome(p, i, after, age(i)))

    def ship(self, i):
        s = self.store.snapshot(i["project"])
        self.store.move(i["id"], ("approved", "built", "build_failed"), status="shipped", shipped=now().date().isoformat(), build="",
                        baseline=s["metrics"].get(i["metric"]) if s else None)

    # --- the weekly report
    def report_week(self):
        """The date of the report day this week's report belongs to."""
        back = (now().weekday() - DAYS.index(setting(self.store, "report_day"))) % 7
        return (now().date() - datetime.timedelta(days=back)).isoformat()

    def report(self):
        week = self.report_week()
        r = self.store.one("SELECT * FROM reports WHERE week=?", week)
        if not r:
            made = write_report(self.store, week)
            if not made:
                return
            r = self.store.one("SELECT * FROM reports WHERE week=?", week)
        if self.store.get("updesk_ok") and r["status"] in ("draft", "sending") and self.store.get("updesk_next") <= now().isoformat():
            self.send(r)

    def send(self, r):
        project = setting(self.store, "updesk_project")
        done = lambda url="": self.store.write("UPDATE reports SET status='sent',url=?,error='' WHERE id=?", url, r["id"])
        try:
            # A task cannot be deleted, so after an unclear answer look before trying again.
            if r["status"] == "sending" and updesk.find(r["title"], project):
                return done()
            self.store.write("UPDATE reports SET status='sending' WHERE id=?", r["id"])
            done(updesk.post(r["title"], r["body"], project))
            self.store.log("weekly report", True)
        except updesk.UpdeskError as e:
            if not isinstance(e, updesk.Unsure):
                self.store.write("UPDATE reports SET status='draft' WHERE id=? AND status='sending'", r["id"])
            self.store.write("UPDATE reports SET error=? WHERE id=?", str(e), r["id"])
            self.store.set("updesk_next", (now() + datetime.timedelta(hours=6)).isoformat())
            self.store.log("weekly report", False, error=str(e))

    # --- one wake-up of the background job
    def ready(self, who):
        return self.store.get("blocked_until:" + who) <= now().isoformat()

    def open_review(self):
        """The review to carry on with, or a new one when the day still has room."""
        for r in self.store.rows("SELECT * FROM reviews WHERE status='open' ORDER BY id"):
            p = self.store.project(r["project"])
            if p["enabled"] and p["send_ok"] and r["next_try"] <= now().isoformat():
                return r
        if on_hold(self.store):
            return None
        if self.store.one("SELECT COUNT(*) n FROM reviews WHERE started>=?", now().date().isoformat())["n"] >= setting(self.store, "projects_per_day"):
            return None
        busy = {r["project"] for r in self.store.rows("SELECT project FROM reviews WHERE status='open'")}
        nxt = [s for s in due(self.store) if s not in busy]
        return self.start_review(nxt[0]) if nxt else None

    def start_review(self, slug):
        i = self.store.write("INSERT INTO reviews(project,started) VALUES(?,?)", slug, now().isoformat())
        return self.store.one("SELECT * FROM reviews WHERE id=?", i)

    def wake(self):
        try:
            self.checkpoint()
            self.housekeeping()
            self.report()
            if self.ready("agy"):
                self.tell_builds()
            for _ in range(12):
                self.checkpoint()
                if not self.ready("agy"):
                    break
                i = self.next_build()
                r = None if i else self.open_review()
                if i:
                    self.build(i)
                elif r:
                    self.review(r)
                else:
                    break
            self.store.set("doing", "")
        except Pause as e:
            self.store.set("doing", "")
            if isinstance(e, Spent) and e.until and str(e).startswith("Antigravity"):  # nothing to try before then
                self.store.set("blocked_until:agy", e.until)
            print(now().isoformat(), "stopped:", e, flush=True)


def done_before(i):
    return i["status"] == "build_failed" and i["build_note"].startswith("ALREADY DONE")


JARGON = re.compile(r"\b(API|sync(ed|ing)?|cach(e|ed|ing)|quer(y|ies)|endpoints?|outbox|fuzzy|metadata|backend|timeouts?|deploy(s|ed|ment)?|render(s|ed|ing)?|database|SQL|JSON|HTTP)\b|\w+\.(go|js|mjs|ts|tsx|py|css|html|sql)\b|\w+\(\)", re.I)


def wordy(ans, limits):
    """What is too long or too technical in an answer written for the founder."""
    out = []

    def look(name, v):
        if isinstance(v, dict):
            for k, x in v.items():
                look(k, x)
        elif isinstance(v, list):
            for x in v:
                look(name, x)
        elif name in limits and isinstance(v, str):
            n, odd = len(v.split()), JARGON.search(v)
            if n > limits[name]:
                out.append('"%s" has %d words, the most is %d: %s' % (name, n, limits[name], v))
            if odd:
                out.append('"%s" uses "%s", say it in everyday words: %s' % (name, odd.group(), v))
    look("", ans)
    return out


def age(i):
    return (now().date() - datetime.date.fromisoformat(i["shipped"])).days


def idea_text(p, i):
    out = ["%s: %s" % (k, i[k]) for k in ("title", "problem", "evidence", "proposal") if i[k]]
    if i["sharper"]:
        out.append("smaller version (build this one unless the founder's notes say otherwise): " + i["sharper"])
    return "\n".join(out + ["should move: %s (%s)" % (sense.meaning(p, i["metric"]), i["expected"])])


def write_report(store, week, again=False):
    """Saves one draft for all reviews since the last report. False when there is nothing to tell.
    again: write this week's draft anew with what was reviewed since. A report that was sent, or may have been, is never touched."""
    if again:
        old = store.one("SELECT * FROM reports WHERE week=?", week)
        if old and old["status"] != "draft":
            return False
        if old:
            store.write("UPDATE reviews SET report=0 WHERE report=?", old["id"])
            store.write("DELETE FROM reports WHERE id=? AND status='draft'", old["id"])
    reviews = store.rows("SELECT * FROM reviews WHERE status='done' AND report=0 AND project!='' ORDER BY id")
    if not reviews:
        return False
    link = "http://127.0.0.1:%d" % PORT
    names, lines, total = {p["slug"]: p["name"] for p in store.projects()}, [], 0
    for r in {r["project"]: r for r in reviews}.values():  # a project reviewed twice is listed once, with its latest ideas
        waiting = store.ideas("proposed", project=r["project"])
        ideas = [i for i in waiting if i["created"] >= r["started"]]
        total += len(waiting)
        lines.append("**%s**" % names[r["project"]])
        lines += ["- [%s](%s/idea/%d)" % (re.sub(r"[\[\]\\]", "", i["pitch"] or i["title"]), link, i["id"]) for i in ideas] or ["- Nothing new worth your time this week."]
        if len(waiting) > len(ideas):
            lines.append("- %d from an earlier review still waiting" % (len(waiting) - len(ideas)))
        lines.append("")
    day = datetime.date.fromisoformat(week)
    title = "CoFounder, week of %d %s: %d improvement%s to decide" % (day.day, day.strftime("%b %Y"), total, "" if total == 1 else "s")
    built = store.ideas("built")
    if built:
        lines += ["**Built, ready for you to review**"] + ["- [%s](%s/idea/%d)%s" % (re.sub(r"[\[\]\\]", "", i["pitch"] or i["title"]), link, i["id"], ", with %d reviewer findings to decide" % len(json.loads(i["found"])) if i["found"] != "[]" else "") for i in built] + [""]
    lines.append("Decide in the dashboard: %s (opens on your Mac only)" % link)
    n = store.write("INSERT INTO reports(created,week,title,body) VALUES(?,?,?,?)", now().isoformat(), week, title, "\n".join(lines))
    for r in reviews:
        store.write("UPDATE reviews SET report=? WHERE id=?", n, r["id"])
    return True


# --- limits no agent can talk its way past
FORBIDDEN = re.compile(
    r"(^|/)(\.env[^/]*|\.git[^/]*|\.npmrc|\.claude|\.gemini|\.agents?|\.mcp\.json|\.vscode|\.husky|CLAUDE\.md|AGENTS\.md|GEMINI\.md)(/|$)"
    r"|(^|/)(deploy|deployment|infra|k8s|terraform|helm)/"
    r"|(^|/)(Dockerfile[^/]*|docker-compose[^/]*|compose\.ya?ml|Procfile|vercel\.json|netlify\.toml|firebase\.json|fly\.toml|render\.yaml|railway\.\w+|wrangler\.\w+|nixpacks\.toml|nginx[^/]*\.conf|Caddyfile|start\.sh|[^/]*\.service)$"
    r"|(^|/)(go\.(mod|sum)|package\.json|package-lock\.json|pnpm-(lock|workspace)\.yaml|yarn\.lock|bun\.lockb?|requirements[^/]*\.txt|pyproject\.toml|uv\.lock|Pipfile[^/]*|Gemfile[^/]*|Cargo\.(toml|lock))$"
    r"|(^|/)(node_modules|vendor)/|(credential|secret|service[-_]?account)[^/]*\.(json|ya?ml|toml|txt)$|\.(db|sqlite3?|pem|key|p12|pfx)$", re.I)


UNCHANGED = "No files were changed."


def policy(tree):
    github.git("add", "-A", "-N", ".", cwd=tree)
    raw = github.git("-c", "core.quotepath=false", "diff", "--numstat", "--no-renames", "--no-ext-diff", cwd=tree)
    gone = github.git("-c", "core.quotepath=false", "diff", "--name-only", "--no-renames", "--diff-filter=D", cwd=tree).splitlines()
    added = "\n".join(l[1:] for l in github.git("diff", "--no-ext-diff", "--no-textconv", "-U0", cwd=tree).splitlines() if l.startswith("+") and not l.startswith("+++"))
    fails = judge_change([l.split("\t") for l in raw.splitlines()], gone, added)
    modes = github.git("diff", "--summary", "--no-renames", cwd=tree)
    if re.search(r"create mode (120000|160000)", modes):
        fails.append("Links and submodules are not allowed.")
    return fails


def judge_change(numstat, deleted, added=""):
    if not numstat:
        return [UNCHANGED]
    fails, total = [], 0
    for add, rem, name in numstat:
        if not add.isdigit():
            fails.append("%s is a binary file. Leave it out." % name)
            continue
        total += int(add) + int(rem)
        if FORBIDDEN.search(name):
            fails.append("%s must not be changed (secrets, deploy, dependencies and tool settings are off limits). Restore it." % name)
        if sense.TEST.search(name) and int(rem) > int(add) and name not in deleted:
            fails.append("%s lost test lines. Existing tests must stay." % name)
    fails += ["%s was deleted. Restore the test file." % n for n in deleted if sense.TEST.search(n)]
    if re.search(r"(?m)^\s*(t\.Skip(Now|f)?\(|(it|test|describe)\.(skip|only)\(|xit\(|xdescribe\(|@(pytest\.mark|unittest)\.skip)", added):
        fails.append("Tests must not be skipped or singled out.")
    if safe.SECRET_TEXT.search(added) or any(safe.looks_random(m) for m in safe.ASSIGNED.findall(added)):
        fails.append("The change contains what looks like a secret.")
    if total > MAX_CHANGED_LINES:
        fails.append("%d lines changed; the limit is %d. Make it smaller." % (total, MAX_CHANGED_LINES))
    return fails
