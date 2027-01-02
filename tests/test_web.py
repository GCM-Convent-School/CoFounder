import http.client, json, threading, unittest, urllib.parse
import base
from base import idea, project, store, verdict
import web
from conf import PORT

H = "127.0.0.1:%d" % PORT


class Web(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        store().close()
        web.start = lambda *a: c.started.append(a)
        c.started = []
        web.refresh = lambda s: None  # tests never ask the real engines
        c.srv = web.http.server.ThreadingHTTPServer(("127.0.0.1", PORT), web.Handler)
        threading.Thread(target=c.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(c):
        c.srv.shutdown()
        c.srv.server_close()

    def setUp(self):
        self.s = web.Store(web.path("state.db"))
        for t in ("projects", "ideas", "runs", "kv", "reviews", "reports", "remarks", "talk", "jobs"):
            self.s.write("DELETE FROM " + t)
        self.p = project(self.s)
        self.i = self.s.add_idea("demo", "x", idea("<script>alert(1)</script>"))
        self.s.judge({self.i: verdict()}, 3)

    def tearDown(self):
        self.s.close()

    def req(self, method, url, form=None, **h):
        headers, body = {"Host": H, "Cookie": "a=b; cofounder=" + web.pass_()}, None
        if form is not None:
            body = urllib.parse.urlencode(dict({"key": web.token()}, **form))
            headers.update({"Content-Type": "application/x-www-form-urlencoded", "Origin": "http://" + H})
        headers.update({k.replace("_", "-"): v for k, v in h.items()})
        c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
        c.request(method, url, body, {k: v for k, v in headers.items() if v is not None})
        r = c.getresponse()
        out = r.status, r.read().decode(), r
        c.close()
        return out

    def test_every_page_opens_and_escapes(self):
        self.s.add_snapshot("demo", {"todo_count": 3, "checks_failing": 0}, {"checks": {"t": "passes"}})
        for u in ("/", "/ideas", "/decide", "/app.js", "/more", "/decide?did=%d" % self.i, "/projects", "/project/demo", "/idea/%d" % self.i, "/builds", "/report", "/agents", "/log", "/settings"):
            st, body, r = self.req("GET", u)
            self.assertEqual(st, 200, u)
            self.assertNotIn("<script>", body)
            self.assertIn("default-src 'none'", r.headers["Content-Security-Policy"])
            # "no-referrer" makes browsers send "Origin: null" with our own forms, and every button would be refused
            self.assertEqual(r.headers["Referrer-Policy"], "same-origin")
        self.assertEqual(self.req("GET", "/idea/999")[0], 404)

    def test_other_websites_are_refused(self):
        do, u = {"do": "accept", "note": ""}, "/idea/%d/decide" % self.i
        self.assertEqual(self.req("GET", "/", Host="evil.example:%d" % PORT)[0], 403)
        self.assertEqual(self.req("POST", u, do, Origin="https://evil.example")[0], 403)
        self.assertEqual(self.req("POST", u, do, Origin=None)[0], 403)
        self.assertEqual(self.req("POST", u, do, Origin="null")[0], 403)
        self.assertEqual(self.req("POST", u, dict(do, key="wrong"))[0], 403)
        self.assertEqual(self.req("GET", "/", Sec_Fetch_Site="cross-site", Sec_Fetch_Mode="no-cors")[0], 403)
        self.assertEqual(self.req("GET", "/", Sec_Fetch_Site="cross-site", Sec_Fetch_Mode="navigate")[0], 200)
        self.assertEqual(self.s.idea(self.i)["status"], "proposed")

    def test_browser_must_be_signed_in(self):
        """Code under test can reach this port, so an open page alone must give nothing away."""
        for cookie in (None, "cofounder=", "cofounder=" + web.token()):
            st, body, _ = self.req("GET", "/", Cookie=cookie)
            self.assertEqual(st, 401)
            self.assertNotIn(web.token(), body)
        self.assertEqual(self.req("POST", "/pause", {"on": "1"}, Cookie=None)[0], 401)
        u = web.ticket().split(str(PORT))[1]
        st, _, r = self.req("GET", u, Cookie=None)
        self.assertEqual((st, web.pass_() in r.headers["Set-Cookie"]), (303, True))
        self.assertEqual(self.req("GET", u, Cookie=None)[0], 401)  # works once

    def test_reject_needs_a_reason_and_accept_keeps_notes(self):
        u = "/idea/%d/decide" % self.i
        self.assertEqual(self.req("POST", u, {"do": "reject", "note": "  "})[0], 400)
        self.assertEqual(self.s.idea(self.i)["status"], "proposed")
        self.assertEqual(self.req("POST", u, {"do": "accept", "note": "small please"})[0], 303)
        self.assertEqual((self.s.idea(self.i)["status"], self.s.idea(self.i)["reason"]), ("approved", "small please"))
        self.assertEqual(self.req("POST", u, {"do": "reject", "note": "changed my mind"})[0], 303)
        self.assertEqual(self.s.idea(self.i)["status"], "rejected")

    def test_today_goes_one_idea_at_a_time_with_undo(self):
        j = self.s.add_idea("demo", "x", idea("Second matter")); self.s.update(j, status="proposed", score=1, pitch="Parents find it faster")
        body = self.req("GET", "/decide")[1]
        self.assertIn("1 of 2", body); self.assertNotIn("Parents find it faster", body)
        st, _, r = self.req("POST", "/idea/%d/decide" % self.i, {"do": "no1", "note": "really"})
        self.assertEqual((st, r.headers["Location"], self.s.idea(self.i)["reason"]), (303, "/decide?did=%d" % self.i, "Too big for what it gives: really"))
        body = self.req("GET", r.headers["Location"])[1]
        self.assertIn("2 of 2", body); self.assertIn("Parents find it faster", body); self.assertIn("Undo", body)
        self.req("POST", "/idea/%d/undo" % self.i, {})
        self.assertEqual(self.s.idea(self.i)["status"], "proposed")
        self.req("POST", "/idea/%d/decide" % self.i, {"do": "later", "note": "ask Ravi"})
        i = self.s.idea(self.i)
        self.assertEqual((i["status"], i["reason"]), ("proposed", "ask Ravi")); self.assertGreater(i["later"], i["created"][:10])
        self.assertIn("1 of 1", self.req("GET", "/decide")[1])
        self.req("POST", "/idea/%d/decide" % j, {"do": "accept", "note": ""})
        self.assertIn("That is everything for today", self.req("GET", "/decide")[1])
        self.assertEqual(self.req("POST", "/idea/%d/decide" % self.i, {"do": "no9", "note": "x"})[0], 400)

    def test_today_names_the_build_that_really_comes_first(self):
        j = self.s.add_idea("demo", "x", idea("Second matter")); self.s.update(j, status="proposed", score=99, pitch="Newer but higher")
        self.s.update(self.i, status="approved", decided="2020-01-01T00:00:00", pitch="Older decision")
        r = self.req("POST", "/idea/%d/decide" % j, {"do": "accept", "note": ""})[2]
        body = self.req("GET", r.headers["Location"])[1]
        self.assertIn("after 1 other.", body); self.assertIn("Antigravity builds “Older decision”", body); self.assertIn("1 more after it", body)

    def test_every_task_has_one_button_that_completes_it(self):
        s, i, press = self.s, self.i, lambda: self.req("POST", "/idea/%d/complete" % self.i, {})[0]
        del self.started[:]
        see = lambda: self.req("GET", "/")[1]
        self.assertIn("Accept and complete now", see())
        self.assertEqual(press(), 303)
        self.assertEqual((s.idea(i)["status"], web.engine.rushed(s), self.started), ("approved", [i], [("rush",)]))
        self.assertNotIn(">Complete now<", see()); self.assertIn("starts as soon as", see())
        self.assertEqual(press(), 400)  # a second press changes nothing
        s.set("rush:%d" % i, "")
        self.assertIn(">Complete now<", see())
        s.set("doing", "Building #%d x: write" % i); self.assertEqual(press(), 400); s.set("doing", "")
        s.update(i, status="build_failed", build_note="Stopped"); self.assertIn("Try again now", see()); press(); self.assertEqual(s.idea(i)["status"], "approved"); s.set("rush:%d" % i, "")
        s.update(i, status="build_failed", build_note="ALREADY DONE: a.py"); self.assertIn("Yes, it is done", see()); press(); self.assertEqual(s.idea(i)["status"], "shipped")
        s.update(i, status="built", build_note="", found="[]"); self.assertEqual(press(), 400)  # a finished build needs your eyes, not a button
        s.update(i, found='["a", "b"]'); self.assertIn("Fix all 2 now", see())
        s.update(i, kind="people", status="proposed", found="[]"); self.assertIn("Accept, we will do it", see()); press(); self.assertEqual((s.idea(i)["status"], web.engine.rushed(s)), ("approved", []))
        s.update(i, kind="people", status="approved", found="[]", steps='[{"text": "Call", "done": false}]'); self.assertIn("Mark as complete", see()); press()
        self.assertEqual((s.idea(i)["status"], json.loads(s.idea(i)["steps"])[0]["done"]), ("shipped", True))
        s.update(i, kind="code", status="approved"); j = s.add_idea("demo", "x", idea("Other")); s.update(j, status="approved")
        self.assertIn("Complete all 2 now", see()); self.req("POST", "/complete-all", {})
        self.assertEqual(sorted(web.engine.rushed(s)), [i, j])
        s.write("DELETE FROM kv"); s.update(i, status="proposed"); self.req("POST", "/idea/%d/decide" % i, {"do": "now", "note": "small"})
        self.assertEqual((s.idea(i)["reason"], web.engine.rushed(s)), ("small", [i]))

    def test_you_choose_who_builds_and_see_what_each_has_left(self):
        self.s.set("limits:claude", json.dumps([["Current week <all>", 43, "Jan 4"]])); self.s.set("quota_at:claude", "2027-01-02T10:00:00")
        body = self.req("GET", "/settings")[1]
        self.s.set("limits:agy", json.dumps([["Gemini Models Weekly", 77, "5 Jan"], ["Gemini Models Five Hour", 8, "14:12"]]))
        home = self.req("GET", "/")[1]
        for x in ('Week left: Antigravity <b>77%</b> · Claude <b>43%</b>', '<b class="big">77%</b>', '<b class="big">43%</b>', "Short limit: 8% left"): self.assertIn(x, home)
        self.s.set("limits:agy", "")
        self.assertIn("43% left", body); self.assertIn("Current week &lt;all&gt;", body); self.assertIn("Not read yet", body)
        self.s.update(self.i, status="approved", decided="2020-01-01T00:00:00")
        self.assertIn("Switch to Claude", self.req("GET", "/idea/%d" % self.i)[1])
        self.req("POST", "/idea/%d/builder" % self.i, {"to": "Claude"})
        self.assertEqual((web.engine.builder(self.s, self.s.idea(self.i)), web.engine.builder(self.s)), ("Claude", "Antigravity"))
        self.assertIn("Next for Claude", self.req("GET", "/")[1])
        self.req("POST", "/builder", {"to": "Claude"}); self.assertEqual(web.engine.builder(self.s), "Claude")
        self.assertEqual(self.req("POST", "/builder", {"to": "Cursor"})[0], 400)
        self.assertEqual(self.req("POST", "/settings", {"model_build_agy": "same", "model_review": "same"})[0], 400)
        self.s.update(self.i, status="build_failed", build_note="ALREADY DONE: a.py")
        self.assertIn("This looks already done", self.req("GET", "/idea/%d" % self.i)[1])

    def test_you_choose_the_model_of_each_agent(self):
        use = lambda a, m: self.req("POST", "/agent/%s/model" % a, {"model": m})[0]
        self.assertEqual((use("talk", "opus"), use("desk", "sonnet")), (303, 303))
        self.assertEqual((web.setting(self.s, "model_talk"), web.setting(self.s, "model_desk")), ("opus", "sonnet"))
        self.assertIn('<option value="opus" selected>Claude Opus', self.req("GET", "/agents")[1])
        self.assertIn("Claude Sonnet, change", self.req("GET", "/")[1]); self.assertIn("Claude Opus, change", self.req("GET", "/idea/%d" % self.i)[1])
        self.assertEqual((use("scan", "opus"), use("nobody", "opus"), use("critic", web.setting(self.s, "model_scan"))), (400, 404, 400))
        use("build", "sonnet"); self.assertEqual((web.engine.builder(self.s), web.setting(self.s, "model_build")), ("Claude", "sonnet"))
        use("build", "gemini-helium-low"); self.assertEqual((web.engine.builder(self.s), web.setting(self.s, "model_build_agy")), ("Antigravity", "gemini-helium-low"))
        self.s.set("set:model_brain", "old-model"); self.assertIn('<option value="old-model" selected>', self.req("GET", "/settings")[1])

    def test_a_used_up_limit_offers_another_model_or_a_time(self):
        s, i = self.s, self.i
        s.update(i, status="approved", decided="2020-01-01T00:00:00"); s.set("quota_at", web.now().isoformat())
        s.set("limits:agy", json.dumps([["Gemini Five Hour", 0, (web.now() + web.datetime.timedelta(hours=1)).strftime("%-d %b, %H:%M")]]))
        for page in ("/", "/idea/%d" % i):
            body = self.req("GET", page)[1]
            for x in ("short limit is used up until", "Use Claude Opus now", "Use Claude Sonnet now", "Continue at "): self.assertIn(x, body)
            self.assertNotIn(">Complete now<", body)
        self.req("POST", "/idea/%d/wait" % i, {"on": "1"}); self.assertTrue(s.get("resume:%d" % i)); self.assertIn("It continues by itself", self.req("GET", "/")[1])
        self.assertEqual(self.req("POST", "/idea/%d/go" % i, {"model": "gemini-helium-low"})[0], 400)
        self.req("POST", "/idea/%d/go" % i, {"model": "sonnet"})
        self.assertEqual((web.engine.writer(s, s.idea(i)), s.get("resume:%d" % i), web.engine.rushed(s)), ("sonnet", "", [i]))
        self.assertNotIn("used up until", self.req("GET", "/idea/%d" % i)[1].split('id="chat"')[0])
        s.set("set:model_desk", "gemini-helium-low"); self.assertIn("Talk with Claude Opus", self.req("GET", "/")[1])
        self.assertEqual(self.req("POST", "/agent/desk/model", {"model": "opus", "back": "/"})[0], 303); self.assertNotIn("Talk with Claude", self.req("GET", "/")[1])

    def test_talking_leads_to_a_decision_only_when_you_press(self):
        i, hub, asked = self.i, web.live.HUB, []
        real, hub.say = hub.say, lambda key, text, s: asked.append((key, text)) or True
        try:
            self.assertEqual(self.req("POST", "/idea/%d/say" % i, {"text": " "})[0], 400)
            self.req("POST", "/idea/%d/say" % i, {"text": "Why?"}); self.req("POST", "/desk/say", {"text": "", "quick": "What first?"})
            self.assertEqual(asked, [(i, "Why?"), (0, "What first?")])
        finally:
            hub.say = real
        self.s.update(i, reason="Phones first")
        self.s.say(i, "you", "Why <b>now</b>?")
        m = self.s.say(i, "cofounder", "Because.", "accept", "Keep it <small>", ["Reading <x>.py"])
        for u in ("/idea/%d" % i, "/decide", "/chat/%d" % i):
            body = self.req("GET", u)[1]
            self.assertIn("Why &lt;b&gt;now", body); self.assertIn("Keep it &lt;small&gt;", body); self.assertIn("Reading the app", body); self.assertNotIn("&gt;.py", body); self.assertIn("Yes, build it this way", body)
        self.assertEqual(self.s.idea(i)["status"], "proposed")
        self.assertEqual(self.req("POST", "/idea/%d/offer" % i, {"m": "999"})[0], 400)
        self.assertEqual(self.req("POST", "/idea/%d/offer" % i, {"m": m, "note": "do something else"})[0], 303)
        self.assertEqual((self.s.idea(i)["status"], self.s.idea(i)["reason"]), ("approved", "Phones first\nKeep it <small>"))
        self.assertEqual(self.req("POST", "/idea/%d/offer" % i, {"m": m})[0], 400)  # once only
        m = self.s.say(i, "cofounder", "ok", "remember", "No new pages")
        self.req("POST", "/idea/%d/offer" % i, {"m": m})
        self.assertIn("No new pages", web.read(web.github.folder(self.p, "founder.md")))

    def test_the_desk_can_decide_and_start_work(self):
        started, real = [], web.start
        web.start = lambda *a: started.append(a)
        try:
            press = lambda what, note="": self.req("POST", "/desk/offer", {"m": self.s.say(0, "cofounder", "ok", what, note)})[0]
            self.assertEqual(press("accept %d" % self.i, "Small"), 303)
            self.assertEqual((self.s.idea(self.i)["status"], self.s.idea(self.i)["reason"]), ("approved", "Small"))
            self.assertEqual((press("build %d" % self.i), press("review demo"), press("review nowhere"), press("accept 999", "x")), (303, 303, 400, 400))
            self.assertEqual(started, [("rush",), ("review", "demo")])
        finally:
            web.start = real

    def test_live_sends_changes_as_they_happen_and_only_to_you(self):
        self.assertEqual(self.req("GET", "/live", Cookie="a=b")[0], 401)
        self.assertEqual(self.req("GET", "/live", Sec_Fetch_Site="cross-site", Sec_Fetch_Mode="cors")[0], 403)
        c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
        c.request("GET", "/live", headers={"Host": H, "Cookie": "cofounder=" + web.pass_()})
        r = c.getresponse()
        nxt = lambda: self.event(r)
        self.assertIn("now", nxt()["parts"])
        job = web.engine.Job(self.s, "scan", "demo")
        job.step("Reading <b>a.py")
        seen = ""
        while "<li>Reading the app</li>" not in seen:
            seen = nxt().get("parts", {}).get("now", "")
        web.live.HUB.turns[self.i] = {"busy": True, "steps": ["x"], "text": "He"}
        web.live.HUB.changed()
        self.assertEqual(nxt()["turns"][str(self.i)]["text"], "He")
        web.live.HUB.turns.clear()
        job.end(True)
        c.close()

    def event(self, r):
        while True:
            line = r.readline()
            if line.startswith(b"data: "):
                return json.loads(line[6:])

    def test_undo_cannot_reach_old_or_built_work(self):
        for f in (dict(status="built", branch="b"), dict(status="approved", branch="", decided="2020-01-01"), dict(status="approved", build="{}", decided=web.now().isoformat())):
            self.s.update(self.i, **f)
            self.assertEqual(self.req("POST", "/idea/%d/undo" % self.i, {})[0], 400, f)

    def test_remarks_reach_one_project_or_all(self):
        self.req("POST", "/tell", {"text": "Phones first", "about": ""})
        self.req("POST", "/tell", {"text": "No new pages", "about": "demo"})
        ctx = "\n".join(web.engine.Engine(self.s).context(self.p))
        self.assertIn("Phones first", ctx); self.assertIn("No new pages", ctx)
        self.assertEqual(self.req("POST", "/tell", {"text": " ", "about": ""})[0], 400)
        self.assertEqual(self.req("POST", "/tell", {"text": "x", "about": "../../x"})[0], 400)

    def test_opens_by_itself_once_a_day_when_you_are_back(self):
        e, real = web.engine, web.engine.idle_seconds
        try:
            e.idle_seconds = lambda: 5
            self.assertFalse(e.should_open(self.s))
            self.s.set("news", "1"); self.assertTrue(e.should_open(self.s))
            e.idle_seconds = lambda: 900; self.assertFalse(e.should_open(self.s))
            e.idle_seconds = lambda: 5; self.s.set("opened", web.now().date().isoformat()); self.assertFalse(e.should_open(self.s))
            self.s.set("opened", ""); self.s.set("set:open_by_itself", "No"); self.assertFalse(e.should_open(self.s))
        finally:
            e.idle_seconds = real

    def test_fixing_needs_a_tick(self):
        self.s.update(self.i, status="built", branch="", found='["<b>one</b>"]')
        body = self.req("GET", "/idea/%d" % self.i)[1]
        self.assertIn("&lt;b&gt;one", body); self.assertIn('name="f0"', body)
        self.assertEqual(self.req("POST", "/idea/%d/fix" % self.i, {})[0], 400)
        self.assertEqual(self.s.idea(self.i)["status"], "built")

    def test_the_founder_sees_no_code(self):
        bug = "Marks get lost. (frappe.go:12 ignores f(x) errors)"
        self.s.update(self.i, status="built", branch="cofounder/idea-1", found=json.dumps([bug, "Slow (a.js:1)"]), build_note="Changed `main.go`", cost="Marks stay stuck", gain="Marks arrive",
                      told=json.dumps({"note": "x", "problems": {bug: {"title": "Marks can vanish", "when": "You save twice.", "level": "fix"}}}))
        body = self.req("GET", "/idea/%d" % self.i)[1]
        seen, dev = body.split("For your developer", 1)
        for word in ("frappe.go", "a.js", "main.go", "git ", "cofounder/idea-1"):
            self.assertNotIn(word, seen); self.assertIn(word, dev)
        self.assertIn("Marks can vanish", seen); self.assertIn('name="f0" value="1" checked', seen); self.assertIn('name="f1" value="1">', seen)
        self.assertEqual(web.short("Slow (a.js:1)"), "Slow")
        self.assertEqual(web.plain_steps(["Reading a.go", "Reading b.go", "Searching the web for “x”"]), ["Reading the app, 2 places", "Searching the web for “x”"])

    def test_the_chat_adds_and_changes_tasks_only_when_you_press(self):
        s, key = self.s, self.i
        press = lambda what, note, key=key: self.req("POST", "/idea/%d/offer" % key if key else "/desk/offer", {"m": s.say(key, "cofounder", "ok", what, note)})
        last = lambda: s.one("SELECT * FROM ideas ORDER BY id DESC")
        before = last()["id"]; s.say(key, "cofounder", "ok", "add", "Parents see fees\nShow it"); self.assertEqual(last()["id"], before)
        self.assertEqual(press("add", "Parents see the exam dates\nPut the dates on the first page.\nPhones first.")[0], 303)
        n = last(); self.assertEqual((n["status"], n["kind"], n["pitch"], n["project"], n["proposal"]), ("approved", "code", "Parents see the exam dates", "demo", "Put the dates on the first page.\nPhones first."))
        self.assertIn(n["id"], [x["id"] for x in web.engine.build_queue(s)]); self.assertIn("What you asked for", self.req("GET", "/idea/%d" % n["id"])[1])
        self.assertEqual(press("add", "Parents see the exam dates\nAgain")[0], 400)
        n = s.add_idea("demo", "x", idea("Teachers hear about it", kind="people")); s.update(n, status="approved", steps='[{"text": "Call them", "done": true}, {"text": "Write a note", "done": false}]')
        press("change %d" % n, "- Call them\n2. Send a message", 0)
        self.assertEqual([(x["text"], x["done"]) for x in json.loads(s.idea(n)["steps"])], [("Call them", True), ("Send a message", False)])
        s.update(key, status="proposed", build=""); press("change", "Only for Class 10"); i = s.idea(key); self.assertEqual((i["status"], i["reason"]), ("proposed", "Only for Class 10"))
        s.update(key, status="approved", build='{"phase": "write"}'); self.assertEqual(press("change", "x")[0], 400)

    def test_my_list_holds_everything_that_waits_for_you(self):
        s, see = self.s, lambda: self.req("GET", "/mine")[1]
        s.update(self.i, status="built", pitch="Marks arrive", found="[]")
        n = s.add_idea("demo", "x", idea("Tell teachers", kind="people")); s.update(n, status="approved", steps='[{"text": "Call them", "done": false}, {"text": "Write a note", "done": false}]')
        self.assertEqual(self.req("POST", "/mine/add", {"text": "Pay <the> bill", "about": ""})[0], 303)
        self.assertEqual(self.req("POST", "/mine/add", {"text": " "})[0], 400); self.assertEqual(self.req("POST", "/mine/add", {"text": "x", "about": "../x"})[0], 400)
        body = see()
        for x in ("Marks arrive", "Call them", "Pay &lt;the&gt; bill", "My list <b>%d</b>" % body.count('class="row"')):
            self.assertIn(x, body)
        self.assertNotIn("Write a note", body)  # one step at a time
        self.assertEqual(self.req("POST", "/idea/%d/tick" % n, {"n": "0", "back": "mine"})[0], 303); self.assertIn("Write a note", see())
        m = s.say(0, "cofounder", "ok", "todo", "- Call Asha\n- Pay <the> bill"); self.assertEqual(len(s.todos()), 1)
        self.req("POST", "/desk/offer", {"m": m}); self.assertEqual([x["text"] for x in s.todos()], ["Pay <the> bill", "Call Asha"])
        one = s.todos()[0]["id"]; self.req("POST", "/desk/offer", {"m": s.say(0, "cofounder", "ok", "done %d" % one)})
        self.assertEqual([x["text"] for x in s.todos()], ["Call Asha"]); self.assertIn("Done this week (1)", see())
        self.req("POST", "/mine/%d/undo" % one, {}); self.assertEqual(len(s.todos()), 2)

    def test_people_ideas_become_checklists(self):
        i = self.s.add_idea("demo", "x", idea("Call teachers", kind="people", steps=["Call", "Write"]))
        self.s.update(i, status="proposed")
        self.req("POST", "/idea/%d/decide" % i, {"do": "accept", "note": ""})
        self.assertEqual(self.req("POST", "/idea/%d/tick" % i, {"n": "1"})[0], 303)
        self.assertEqual([x["done"] for x in json.loads(self.s.idea(i)["steps"])], [False, True])
        self.assertEqual(self.req("POST", "/idea/%d/tick" % i, {"n": "9"})[0], 400)
        self.req("POST", "/idea/%d/shipped" % i, {})
        self.assertEqual(self.s.idea(i)["status"], "shipped")

    def test_switches_settings_and_remarks(self):
        self.req("POST", "/project/demo/switch", {})
        self.assertEqual(self.s.project("demo")["enabled"], 0)
        self.assertEqual(self.req("POST", "/project/demo/save", {"site": "javascript:x", "rules": ""})[0], 400)
        self.assertEqual(self.req("POST", "/settings", {"idle_minutes": "0"})[0], 400)
        self.assertEqual(self.req("POST", "/settings", {"model_scan": "same", "model_critic": "same"})[0], 400)
        self.assertEqual(self.req("POST", "/settings", {"idle_minutes": "20"})[0], 303)
        self.assertEqual(web.setting(self.s, "idle_minutes"), 20)
        self.req("POST", "/agent/scan", {"text": "Think of parents"})
        self.assertEqual(self.s.remark("scan"), "Think of parents")
        self.assertEqual(self.req("POST", "/report/allow", {"ok": "1"})[0], 400)  # no UpDesk project chosen


if __name__ == "__main__":
    unittest.main()
