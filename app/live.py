"""Conversations that stay open. Each keeps one Antigravity or Claude session warm, so a follow-up is answered in seconds,
and everything it does is passed to the page while it happens. Lives inside the dashboard's own process."""
import glob
import json
import os
import re
import shutil
import subprocess
import threading
import time

import agy
import claude
import engine
import github
import safe
from conf import is_claude, kill, path, setting
from store import Job, Store

IDLE, MOST, LIMIT = 600, 3, 240  # seconds a session may wait, sessions at once, seconds for one answer
DESK = 0  # the conversation about everything; any other number is an idea


def split_reply(text, can):
    """(what to show, button, note). The button is only taken when it is one that can be pressed now."""
    m = re.search(r"(?:^|\n)\s*BUTTON:[ \t]*([^\n]*)(?:\n\s*NOTE:[ \t]*(.*))?\s*$", text, re.S)
    if not m:
        return text.strip(), "", ""
    what, note = m.group(1).strip().strip("`*.").lower(), (m.group(2) or "").strip()[:2000]
    what = what if what in can else what.split(" ")[0]
    ok = what in can and (note or what.split(" ")[0] in ("later", "build", "review", "done"))
    return text[:m.start()].strip(), what if ok else "", note if ok else ""


def showable(text):
    """Text so far, without the button lines or the beginning of them."""
    text = re.split(r"(?:^|\n)\s*BUTTON:", text)[0]
    last = text.rsplit("\n", 1)[-1]
    return text[:len(text) - len(last)] if last and "BUTTON:".startswith(last.strip()) and last.strip() else text


STOPS = (engine.Pause, agy.AgyError, claude.ClaudeError)  # each says in a sentence why there is no answer


def model_for(st, key):
    return setting(st, "model_talk" if key else "model_desk")


class Session:
    def __init__(self, cwd, model, mark, view):
        self.cwd, self.mark, self.view, self.fresh, self.stopped, self.used, self.lock = cwd, mark, view, True, False, time.time(), threading.Lock()
        self.model, self.engine = model, "claude" if is_claude(model) else "agy"
        cmd, env = (claude.chat_command(model), claude.environment()) if self.engine == "claude" else (agy.chat_command(model), None)
        self.proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, errors="replace", bufsize=1, start_new_session=True)

    def alive(self):
        return self.proc.poll() is None

    def send(self, text):
        self.proc.stdin.write(json.dumps({"type" if self.engine == "claude" else "event": "user", "message": {"role": "user", "content": text}}) + "\n")
        self.proc.stdin.flush()

    def events(self):
        """What it says, one event at a time. Lines that are not events are kept in noise."""
        self.noise = ""
        for line in self.proc.stdout:
            try:
                d = json.loads(line)
            except ValueError:
                self.noise += line[:500]
                continue
            if isinstance(d, dict):
                yield from claude.chat_events(d, self.cwd) if self.engine == "claude" else (d,)

    def close(self):
        kill(self.proc)
        for f in (self.proc.stdin, self.proc.stdout):
            try:
                f.close()
            except OSError:
                pass
        if self.view:
            shutil.rmtree(self.view, ignore_errors=True)


class Hub:
    def __init__(self):
        self.cond, self.version = threading.Condition(), 0
        self.turns, self.sessions, self.locks, self.reading = {}, {}, {}, False

    # --- telling the pages
    def changed(self):
        with self.cond:
            self.version += 1
            self.cond.notify_all()

    def wait(self, seen, seconds):
        with self.cond:
            if self.version == seen:
                self.cond.wait(seconds)
            return self.version

    def busy(self, key):
        return bool((self.turns.get(key) or {}).get("busy"))

    # --- sessions
    def session(self, key, st):
        """The open session for this conversation, started when needed. Starting one costs no tokens."""
        with self.cond:
            lock = self.locks.setdefault(key, threading.Lock())
        with lock:
            i = st.idea(key) if key else None
            p = st.project(i["project"]) if i else None
            old, model = self.sessions.get(key), model_for(st, key)
            if p and not p["send_ok"]:
                self.close(key)
                raise engine.Pause("%s is private. Allow its code to be read on the Projects page first." % p["name"])
            mark = json.dumps([model, i and i["branch"], i and i["build_note"]])
            if old and old.alive() and old.mark == mark:
                old.used = time.time()
                return old
            self.close(key)
            e = engine.Engine(st, forced=True)
            self.quota(e, st, model)
            for k in sorted((k for k in list(self.sessions) if not self.busy(k)), key=lambda k: self.sessions[k].used)[:max(0, len(self.sessions) - MOST + 1)]:
                self.close(k)
            view = e.view(p, name="talk-%d" % key) if p else ""
            os.makedirs(path("empty"), exist_ok=True)
            self.sessions[key] = Session(view or path("empty"), model, mark, view)
            return self.sessions[key]

    def quota(self, e, st, model):
        """Reading the quota takes some seconds. When the last reading leaves plenty, the new one is made while you talk."""
        who = "claude" if is_claude(model) else "agy"
        if who == "claude":
            left, at = engine.claude_left(json.loads(st.get("limits:claude") or "[]")), st.get("quota_at:claude")
        else:
            left, at = int(st.get("quota")) if st.get("quota").isdigit() else None, st.get("quota_at")
        if left is not None and left >= setting(st, who + "_min_quota") + 10 and at > engine.ago(seconds=6 * 3600) and not engine.spent(st, model):
            if at < engine.ago(seconds=600) and not self.reading:
                self.reading = True
                threading.Thread(target=self.read_quota, args=(who, model), daemon=True).start()
            return
        e.need_claude(model) if who == "claude" else e.need_agy(recent=600)

    def read_quota(self, who, model):
        st = Store(path("state.db"))
        try:
            e = engine.Engine(st, forced=True)
            e.need_claude(model) if who == "claude" else e.need_agy()
        except STOPS + (OSError,):
            pass  # recorded; the next session stops on it
        finally:
            self.reading = False
            st.close()

    def close(self, key):
        s = self.sessions.pop(key, None)
        if s:
            s.close()

    def close_all(self):
        for k in list(self.sessions):
            self.close(k)

    def tidy(self):
        """Runs for as long as the dashboard does: closes sessions nobody uses."""
        for d in glob.glob(path("projects", "*", "talk-*")):
            shutil.rmtree(d, ignore_errors=True)
        while True:
            time.sleep(30)
            for k, s in list(self.sessions.items()):
                if not self.busy(k) and time.time() - s.used > IDLE:
                    self.close(k)

    def warm(self, key, read=False):
        """Gets a session ready before you press Send. Opening it costs nothing. With read, as you start to type,
        it also reads everything it needs to know, so your question is answered like a follow-up."""
        def work():
            st = Store(path("state.db"))
            try:
                s = self.session(key, st)
                if read:
                    self.brief(s, key, st)
            except STOPS + (OSError,):
                pass  # said properly when a message is sent
            finally:
                st.close()
        threading.Thread(target=work, daemon=True).start()

    def brief(self, s, key, st):
        with s.lock:
            if not s.fresh or self.busy(key):
                return
            s.fresh, start, tokens, ok = False, time.time(), 0, False
            i, e = st.idea(key) if key else None, engine.Engine(st, forced=True)
            text = e.talk_text(i, engine.offers(i), True) if i else e.desk_text(engine.desk_offers(st), True)
            timer = threading.Timer(60, kill, [s.proc])
            timer.start()
            try:
                s.send(text + "\n\nThe founder is still typing. Do not answer anything yet and do not open any file. Reply with the one word: Ready")
                for d in s.events():
                    tokens += ((d.get("step_update") or {}).get("usage") or {}).get("total_tokens", 0)
                    if d.get("event") == "result":
                        ok = d["result"].get("status") == "SUCCESS"
                        break
            except (OSError, ValueError):
                pass
            finally:
                timer.cancel()
            if not ok:
                kill(s.proc)  # the question then gets a new session
            st.log("talk", ok or s.stopped, i["project"] if i else "", s.engine, "reading up", s.model, tokens, round(time.time() - start), "" if ok or s.stopped else "no answer")

    # --- one question and its answer
    def say(self, key, text, st):
        with self.cond:
            if self.busy(key):
                return False
            self.turns[key] = {"busy": True, "steps": [], "text": "", "at": time.time()}
        st.say(key, "you", text)
        threading.Thread(target=self.turn, args=(key,), daemon=True).start()
        self.changed()
        return True

    def stop(self, key):
        s = self.sessions.get(key)
        if s and self.busy(key):
            s.stopped = True
            kill(s.proc)

    def turn(self, key):
        t, st, job, new = self.turns[key], Store(path("state.db")), None, None
        try:
            i = st.idea(key) if key else None
            job = Job(st, "talk", i["project"] if i else "", key, model=model_for(st, key))
            for attempt in (1, 2):
                s = self.session(key, st)
                with s.lock:  # still reading up? then it answers right after
                    reused = not s.fresh
                    new = self.exchange(s, key, i, t, st, job)
                if new or not reused:
                    break
                self.close(key)  # a session that went stale gets one fresh start
            new = new or ("error", "No answer came back this time.", "", "")
        except STOPS as x:
            new = ("error", str(x), "", "")
        except Exception as x:
            engine.Engine(st).trouble("talk", x)
            new = ("error", "Something went wrong on this Mac. Details are in the log.", "", "")
        try:
            st.say(key, *new, steps=t["steps"])
            if job:
                job.end(new[0] != "error")
        finally:
            st.close()
            t["busy"] = False
            self.changed()

    def exchange(self, s, key, i, t, st, job):
        """Sends the message and follows the answer. None when the session died without saying anything."""
        e, start, tokens, done = engine.Engine(st, forced=True), time.time(), 0, None
        can = engine.offers(i) if i else engine.desk_offers(st)
        text = (e.talk_text(i, can, s.fresh) if i else e.desk_text(can, s.fresh))
        s.fresh = False
        t["text"] = ""
        timer = threading.Timer(LIMIT, kill, [s.proc])
        timer.start()
        try:
            s.send(text)
            for d in s.events():
                if d.get("event") == "result":
                    done = d["result"]
                    break
                u = d.get("step_update") or {}
                tokens += (u.get("usage") or {}).get("total_tokens", 0)
                if u.get("text_delta"):
                    t["raw"] = t.get("raw", "") + u["text_delta"]
                    t["text"] = showable(t["raw"]).strip()
                    self.changed()
                told = u.get("told") or agy.step_text(u, s.cwd)
                if told:
                    t["raw"] = t["text"] = ""  # what it said before looking something up is not the answer
                    t["steps"].append(told)
                    job.step(told)
                    self.changed()
        except (BrokenPipeError, OSError, ValueError):
            pass
        finally:
            timer.cancel()
            s.used = time.time()
        noise = getattr(s, "noise", "")
        raw, t["raw"] = t.get("raw", ""), ""
        late = not done and time.time() - start >= LIMIT
        ok = bool(done and done.get("status") == "SUCCESS")
        st.log("talk", ok or s.stopped, i["project"] if i else "", s.engine, "", s.model, tokens, round(time.time() - start),
               "" if ok or s.stopped else safe.scrub(str((done or {}).get("error") or noise or "no answer"))[:400])
        if s.stopped:
            self.close(key)
            return ("cofounder", showable(raw).strip() + "\n\n(You stopped this answer.)", "", "") if showable(raw).strip() else ("error", "Stopped.", "", "")
        if ok:
            shown, what, note = split_reply(raw or done.get("response", ""), can)
            return ("cofounder", shown or "Done.", what, note)
        self.close(key)
        why = noise + str((done or {}).get("error") or "")
        if s.engine == "claude" and claude.signed_out(why):
            raise claude.SignIn("Claude Code is signed out. Run claude auth login in Terminal.")
        if done:
            e.ran_out(st, s.model, why)
        if s.engine == "claude" and done:
            raise claude.ClaudeError("Claude could not answer: " + safe.scrub(why)[:300])
        if s.engine == "agy" and agy.needs_person(why):
            raise agy.SignIn(agy.needs_person(why))
        if late:
            return "error", "This took longer than four minutes, so it was stopped.", "", ""
        return None


HUB = Hub()
