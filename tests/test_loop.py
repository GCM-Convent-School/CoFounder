"""The whole review and build loop with stand-in models and a tiny real project."""
import datetime, json, os, unittest
import base, conf
from base import idea, project, store, verdict
import agy, claude, checks, engine, github, sense
from conf import ago, now, read, save

FILES = {"add.py": "def add(a, b):\n    return a - b\n", "test_add.py": "from add import add\n\ndef test_zero():\n    assert add(0, 0) == 0\n", "README.md": "Adds numbers"}


class Loop(unittest.TestCase):
    def setUp(self):
        self.s = store()
        self.up = base.make_repo("demo", FILES)
        self.p = project(self.s)
        self.saved = [(m, n, getattr(m, n)) for m, n in ((agy, "run"), (agy, "weekly_quota"), (claude, "run"), (claude, "signed_in"), (claude, "limits"), (github, "gh"),
                                                        (checks, "run"), (checks, "fetch_dependencies"), (engine, "why_wait"), (sense, "main_checks"))]
        agy.weekly_quota, claude.signed_in = lambda: 90, lambda: ""
        claude.limits = lambda: [["Current week (all models)", 50, ""]]
        self.s.set("set:builder", "Claude"); self.s.set("set:builds_per_day", "1")
        github.gh, checks.fetch_dependencies = lambda *a: "2", lambda *a: []
        engine.Engine.notify = lambda self, t: None
        self.prompts, self.strict, self.approve, self.gain = [], False, [True], "Less typing"
        agy.run, claude.run = self.agy, self.claude
        checks.run = lambda tree, pd: {"tests": "" if "a + b" in read(tree + "/add.py") or not self.strict else "assert -1 == 3"}
        self.fix = lambda d: save(d + "/add.py", "def add(a, b):\n    return a + b\n")
        self.edits = [self.fix]
        self.e = engine.Engine(self.s, forced=True)

    def tearDown(self):
        for m, n, f in self.saved:
            setattr(m, n, f)
        self.s.close()

    def agy(self, text, model, cwd, schema, minutes=15, on_step=None, write=False):
        on_step and on_step("Reading add.py")
        self.prompts.append(text)
        self.assertEqual(write, "summary" in schema["properties"])  # only a build may write
        if write:
            return {"summary": self.edits.pop(0)(cwd) or "Adds properly now."}, {"tokens": 5, "secs": 1}
        keys, info = set(schema["properties"]), {"tokens": 10, "secs": 1}
        if "ideas" in keys and "gain" in schema["properties"]["ideas"]["items"]["properties"]:
            s = store_reader()
            ids = [i["id"] for i in s.ideas("proposed", "approved")]
            s.close()
            return {"ideas": [dict(id=i, pitch="Short", gain=self.gain, today="t", plan="pl", doubt="d") for i in ids]}, info
        if "ideas" in keys:
            return {"ideas": [idea("Idea %s %d" % (os.urandom(3).hex(), n)) for n in range(2)]}, info
        if "done" in keys:
            return {"done": "Adding works", "try": ["Add 1 and 2"], "problems": [{"n": 1, "title": "Short title", "when": "You add.", "level": "fix"}]}, info
        if "verdicts" in keys:
            s = store_reader()
            ids = [i["id"] for i in s.ideas("new")]
            s.close()
            return {"verdicts": [dict(verdict(), id=i) for i in ids], "note": "Do this."}, info
        if "approve" in keys:
            ok = self.approve.pop(0)
            return {"approve": ok, "problems": [] if ok else ["add.py:2 wrong"]}, info
        return {"markdown": "```markdown\n- text\n```"}, info

    def claude(self, text, model, cwd, minutes=25, on_step=None):
        self.prompts.append(text)
        self.edits.pop(0)(cwd)
        return "Adds properly now.", {"tokens": 5, "secs": 1}

    def accepted(self, title="Add should add"):
        i = self.s.add_idea("demo", "x", idea(title))
        self.s.update(i, status="approved", decided=now().isoformat(), reason="keep it tiny")
        return self.s.idea(i)

    def test_review_end_to_end(self):
        self.e.review(self.e.start_review("demo"))
        r = self.s.one("SELECT * FROM reviews")
        self.assertEqual((r["status"], r["note"], r["error"]), ("done", "Do this.", ""))
        self.assertEqual((len(self.s.ideas("proposed")), len(self.s.ideas("parked"))), (3, 3))
        self.assertEqual(read(github.folder(self.p, "brain.md")), "- text")
        self.assertEqual(engine.due(self.s), [])

    def test_ideas_get_plain_words_and_a_bad_answer_does_not_stop_the_review(self):
        self.gain = None  # breaks the explainer
        self.e.review(self.e.start_review("demo"))
        self.assertEqual(self.s.one("SELECT status FROM reviews")["status"], "done")
        self.assertEqual({i["gain"] for i in self.s.ideas("proposed")}, {""})
        self.gain = "Less typing"
        self.e.do_explain(self.p)
        self.assertEqual({(i["pitch"], i["gain"], i["doubt"]) for i in self.s.ideas("proposed")}, {("Short", "Less typing", "d")})

    def test_coming_back_stops_after_the_step_and_later_resumes(self):
        self.e.forced, calls = False, []
        engine.why_wait = lambda s: calls.append(1) or ("busy" if len(calls) == 3 else "")
        r = self.e.start_review("demo")
        self.assertRaises(engine.Pause, self.e.review, r)
        self.assertEqual(json.loads(self.s.one("SELECT done FROM reviews")["done"]), ["update", "measure"])
        self.s.write("UPDATE reviews SET started=?", ago(days=1))
        nxt = self.e.open_review()
        self.assertEqual(nxt["id"], r["id"])
        self.e.review(nxt)
        self.assertEqual(self.s.one("SELECT status FROM reviews")["status"], "done")

    def test_one_project_a_day(self):
        self.s.set("set:pending_first", "No")
        project(self.s, "other", commits=-1)
        self.e.review(self.e.open_review())
        self.assertIsNone(self.e.open_review())

    def test_pending_work_comes_before_new_ideas(self):
        """Accepted, unchecked and undecided work each hold back a new review. Checklists, dropped ideas and projects that are off do not."""
        i = self.accepted()["id"]
        for st, kind, held in (("approved", "code", True), ("built", "code", True), ("build_failed", "code", True), ("proposed", "people", True),
                               ("approved", "people", False), ("rejected", "code", False), ("parked", "code", False), ("shipped", "code", False)):
            self.s.update(i, status=st, kind=kind)
            self.assertEqual(bool(engine.on_hold(self.s)), held, (st, kind))
            if held:
                self.assertIsNone(self.e.open_review())
        self.s.update(i, status="built", kind="code")
        self.s.set_project("demo", enabled=0)
        self.assertEqual(engine.on_hold(self.s), "")
        self.s.set_project("demo", enabled=1)
        under_way = self.e.start_review("demo")["id"]
        self.assertEqual(self.e.open_review()["id"], under_way)
        self.s.write("DELETE FROM reviews")
        self.s.set("set:pending_first", "No")
        self.assertEqual(self.e.open_review()["project"], "demo")

    def test_remarks_and_notes_reach_the_prompts(self):
        self.s.write("INSERT INTO remarks VALUES('build','Prefer boring code')")
        self.e.build(self.accepted())
        self.assertIn("Prefer boring code", self.prompts[0])
        self.assertIn("keep it tiny", self.prompts[0])

    def test_build_makes_a_branch_and_nothing_else(self):
        i = self.accepted()
        self.e.build(i)
        i = self.s.idea(i["id"])
        self.assertEqual((i["status"], i["branch"]), ("built", "cofounder/idea-%d" % i["id"]), i["build_note"])
        repo = github.folder(self.p, "repo")
        self.assertIn("a + b", github.git("show", i["branch"] + ":add.py", cwd=repo))
        self.assertIn("a - b", github.git("show", "origin/main:add.py", cwd=repo))
        self.assertEqual(github.git("log", "-1", "--format=%B", i["branch"], cwd=repo).strip(), "Add should add\n\nCoFounder-Idea: %d" % i["id"])
        self.assertRaises(RuntimeError, github.git, "push", "origin", i["branch"], cwd=repo)
        self.assertEqual(os.listdir(github.folder(self.p, "builds")), [])
        self.assertEqual(self.e.builds_today(), 1)
        self.accepted("Another matter")
        self.assertIsNone(self.e.next_build())  # one build a day

    def test_either_engine_builds_and_an_idea_can_have_its_own(self):
        self.s.set("set:builder", ""); self.s.set("set:builds_per_day", "")
        claude.run = lambda *a, **k: self.fail("Claude was not chosen")
        for n in range(3):
            self.edits, self.approve = [self.fix], [True]
            i = self.accepted("Job %d" % n)
            self.assertEqual(self.e.next_build()["id"], i["id"])
            self.e.build(i)
            self.assertEqual(self.s.idea(i["id"])["status"], "built", self.s.idea(i["id"])["build_note"])
        self.assertEqual([r["engine"] for r in self.s.rows("SELECT engine FROM runs WHERE job='build'")], ["agy"] * 3)
        i = self.accepted("One more")
        self.assertIsNone(self.e.next_build())  # three a day
        self.s.set("set:builds_per_day", "4"); self.s.set("builder:%d" % i["id"], "Claude")
        claude.run, self.edits, self.approve = self.claude, [self.fix], [True]
        self.e.build(self.e.next_build())
        self.assertEqual(self.s.one("SELECT engine FROM runs WHERE job='build' ORDER BY id DESC")["engine"], "claude")

    def test_complete_now_goes_first_in_the_order_pressed_past_the_days_limit(self):
        a, b, c = [self.accepted("Job %s" % x)["id"] for x in "abc"]
        self.edits, self.approve = [self.fix] * 3, [True] * 3
        self.e.build(self.s.idea(a))
        self.assertIsNone(self.e.next_build())  # the day is used up
        engine.rush(self.s, c); engine.rush(self.s, b); engine.rush(self.s, c)
        self.assertEqual(engine.rushed(self.s), [c, b])
        self.e.build_rushed()
        self.assertEqual([r["division"] for r in self.s.rows("SELECT division FROM runs WHERE job='build' ORDER BY id")], [str(a), str(c), str(b)])
        self.assertEqual({self.s.idea(x)["status"] for x in (a, b, c)}, {"built"})
        self.assertEqual(engine.rushed(self.s), [])

    def test_a_used_up_limit_is_not_a_failure_and_you_choose_how_to_go_on(self):
        later = (conf.now() + datetime.timedelta(hours=1)).strftime("%-d %b, %H:%M")
        self.s.set("set:builder", "Antigravity")
        a, b = [self.accepted("Job %s" % x)["id"] for x in "ab"]
        real, n = agy.run, []

        def runs_dry(*x, **k):
            n.append(1); agy.limits[:] = [["Gemini Weekly", 90, ""], ["Gemini Five Hour", 0, later]]
            raise agy.AgyError("empty answer (status ERROR)")
        agy.run = runs_dry
        try:
            engine.rush(self.s, a); engine.rush(self.s, b)
            self.e.build_rushed()
            st = json.loads(self.s.idea(a)["build"])
            self.assertEqual((st["tries"], st["phase"], len(n)), (0, "write", 1))  # b was not even tried
            self.assertTrue(self.s.get("resume:%d" % a) and self.s.get("resume:%d" % b)); self.assertEqual(engine.rushed(self.s), [])
            self.assertEqual([m for m, _ in engine.ways_on(self.s, self.s.idea(a))], ["opus", "sonnet"])
            engine.resume(self.s); self.assertEqual(engine.rushed(self.s), [])  # not yet
            used = []

            def both(text, model, cwd, schema=None, **k):
                used.append((model, bool(schema)))
                if schema:
                    return {"approve": True, "problems": []}, {"tokens": 1, "secs": 1}
                self.fix(cwd)
                return "Adds properly now.", {"tokens": 1, "secs": 1}
            claude.run = both
            engine.switch(self.s, self.s.idea(a), "opus"); engine.rush(self.s, a); self.e.quota_at = None
            self.e.build_rushed()
            self.assertEqual((self.s.idea(a)["status"], used), ("built", [("opus", False), ("sonnet", True)]))
            self.assertEqual((self.s.get("model:%d" % a), engine.builder(self.s, self.s.idea(a))), ("", "Antigravity"))  # only for this build
            agy.run, agy.limits[:] = real, [["Gemini Five Hour", 100, later]]
            self.s.set("limits:agy", json.dumps(agy.limits)); self.s.set("resume:%d" % b, ago(minutes=3)); self.edits = [self.fix]
            engine.resume(self.s); self.assertEqual(engine.rushed(self.s), [b])
            self.e.build_rushed(); self.assertEqual(self.s.idea(b)["status"], "built")
        finally:
            agy.limits[:] = []

    def test_stop_clears_everything_you_asked_to_complete(self):
        a, b = [self.accepted("Job %s" % x)["id"] for x in "ab"]
        engine.rush(self.s, a); engine.rush(self.s, b)
        self.s.set("stop", "1")
        self.assertRaises(engine.Pause, self.e.build_rushed)
        self.assertEqual((engine.rushed(self.s), self.s.idea(a)["status"], self.prompts), ([], "approved", []))

    def test_a_second_press_stands_in_line(self):
        import cofounder, threading, time
        told, first = [], threading.Event()

        def slow():
            first.set(); time.sleep(.5); told.append("first")
        t = threading.Thread(target=cofounder.locked, args=(slow,)); t.start(); first.wait(5)
        self.assertIsNone(cofounder.locked(lambda: told.append("background"), quiet=True))
        cofounder.locked(lambda: told.append("second"), wait=True); t.join()
        self.assertEqual(told, ["first", "second"])

    def test_switching_halfway_carries_on_with_the_same_files(self):
        """One engine starts, its work fails a check, the other finishes it."""
        self.strict, sense.main_checks = True, lambda p: {}
        i = self.accepted()

        def half(d):
            save(d + "/other.py", "x = 1\n")
            self.s.set("builder:%d" % i["id"], "Antigravity")
        self.edits = [half, self.fix]
        self.e.build(i)
        self.assertEqual([r["engine"] for r in self.s.rows("SELECT engine FROM runs WHERE job='build'")], ["claude", "agy"])
        self.assertEqual(github.git("diff", "--name-only", "origin/main", self.s.idea(i["id"])["branch"], cwd=github.folder(self.p, "repo")).split(), ["add.py", "other.py"])

    def test_work_that_is_already_done_is_not_built_again(self):
        base.git(self.up, "checkout", "-q", "-b", "side"); base.git(self.up, "commit", "-q", "--allow-empty", "-m", "Make add really add"); base.git(self.up, "checkout", "-q", "main")
        self.s.set("set:builder", "Antigravity")
        self.edits = [lambda d: "ALREADY DONE: add.py line 2"]
        i = self.accepted(); self.e.build(i); i = self.s.idea(i["id"])
        self.assertIn("Make add really add", self.prompts[0])
        self.assertEqual((i["status"], i["branch"], i["build_note"], len(self.prompts)), ("build_failed", "", "ALREADY DONE: add.py line 2", 1))
        self.approve = [True]
        # saying so while changing files does not count
        self.edits = [lambda d: self.fix(d) or "ALREADY DONE: everywhere"]
        j = self.accepted("Again"); self.e.build(j)
        self.assertEqual(self.s.idea(j["id"])["status"], "built")

    def test_claude_stops_when_little_of_its_week_is_left(self):
        claude.limits = lambda: [["Current session", 90, ""], ["Current week (all models)", 19, ""]]
        i = self.accepted()
        self.assertRaises(engine.Pause, self.e.build, i)
        self.assertIn("19%", self.s.get("blocked:claude")); self.assertEqual(self.prompts, [])
        claude.limits = lambda: []  # unreadable is not a reason to stop
        self.e.build(self.s.idea(i["id"]))
        self.assertEqual((self.s.idea(i["id"])["status"], self.s.get("blocked:claude")), ("built", ""))

    def test_failures_go_back_to_the_builder_then_give_up(self):
        self.strict, sense.main_checks = True, lambda p: {}
        self.edits = [lambda d: save(d + "/other.py", "x = 1\n"), self.fix]
        i = self.accepted()
        self.e.build(i)
        self.assertEqual(self.s.idea(i["id"])["status"], "built")
        self.assertIn("assert -1 == 3", self.prompts[1])
        self.edits = [lambda d: save(d + "/package.json", "{}")] * 3
        j = self.accepted("Sneak in packages")
        self.e.build(j)
        j = self.s.idea(j["id"])
        self.assertEqual((j["status"], j["branch"]), ("build_failed", ""))
        self.assertIn("must not be changed", j["build_note"])

    def test_reviewer_findings_wait_for_the_founder(self):
        """Claude fixes only what was ticked, and a failed fix never costs the earlier build."""
        self.approve, repo = [False], github.folder(self.p, "repo")
        real = self.agy
        agy.run = lambda text, *a, **k: ({"approve": False, "problems": ["bad name", "no docs"]}, {"tokens": 1, "secs": 1})
        i = self.accepted(); self.e.build(i); i = self.s.idea(i["id"])
        self.assertEqual((i["status"], json.loads(i["found"]), len(self.prompts)), ("built", ["bad name", "no docs"], 1))
        first = github.git("rev-parse", i["branch"], cwd=repo)
        self.assertTrue(self.e.fix(i, [0]))
        self.assertIsNone(self.e.next_build())  # still one Claude build a day
        # a fix that breaks a rule: the first build stays
        self.edits = [lambda d: save(d + "/package.json", "{}")] * 3
        self.e.build(self.s.idea(i["id"])); i = self.s.idea(i["id"])
        self.assertEqual((i["status"], json.loads(i["found"])), ("built", ["bad name", "no docs"]))
        self.assertEqual(github.git("rev-parse", i["branch"], cwd=repo), first)
        # a fix that works: one commit holding both changes, and the unticked finding still listed
        agy.run, self.approve, self.prompts = real, [True], []
        self.e.fix(i, [0])
        self.edits = [lambda d: save(d + "/other.py", "x = 1\n")]
        self.e.build(self.s.idea(i["id"])); i = self.s.idea(i["id"])
        self.assertEqual((i["status"], json.loads(i["found"])), ("built", ["no docs"]))
        self.assertIn("bad name", self.prompts[0]); self.assertNotIn("no docs", self.prompts[0])
        self.assertEqual(github.git("diff", "--name-only", "origin/main", i["branch"], cwd=repo).split(), ["add.py", "other.py"])
        self.assertEqual(github.git("rev-list", "--count", "origin/main.." + i["branch"], cwd=repo), "1")

    def test_a_known_problem_that_is_gone_leaves_the_list(self):
        real = self.agy
        answer = {"approve": False, "problems": ["old one (a.py:1)", "older one"]}
        agy.run = lambda text, *a, **k: (answer, {"tokens": 1, "secs": 1}) if "approve" in k["schema"]["properties"] else real(text, *a, **k)
        i = self.accepted(); self.e.build(i); i = self.s.idea(i["id"])
        told = json.loads(i["told"])
        self.assertEqual((told["done"], told["note"], list(told["problems"])), ("Adding works", i["build_note"], ["old one (a.py:1)"]))
        self.s.update(i["id"], found=json.dumps(json.loads(i["found"]) + ["The founder asks: names"])); self.s.set("set:builds_per_day", "3")
        self.assertTrue(self.e.fix(self.s.idea(i["id"]), [2]))
        answer = {"approve": False, "problems": ["new one"], "gone": [1, 9]}
        self.edits = [lambda d: save(d + "/other.py", "x = 1\n")]
        self.e.build(self.s.idea(i["id"]))
        self.assertEqual(json.loads(self.s.idea(i["id"])["found"]), ["older one", "new one"])

    def test_long_or_technical_words_are_sent_back_once(self):
        said = [{"ideas": [{"id": 1, "gain": "The sync in db.go runs"}]}, {"ideas": [{"id": 1, "gain": "Marks arrive"}]}]
        self.assertEqual(len(engine.wordy(said[0], {"gain": 3})), 2)
        asked = []
        self.e.ask = lambda agent, p, parts, *a, **k: asked.append(parts) or said[len(asked) - 1]
        self.assertEqual(self.e.plainly("explain", self.p, ["x"], {}, {"gain": 3}), said[1])
        self.assertIn('uses "sync"', asked[1][-1])

    def test_build_resumes_after_interruption_without_writing_again(self):
        i, n = self.accepted(), []

        def quota():
            n.append(1)
            if len(n) == 2:
                raise engine.Pause("quota")
        self.e.need_agy = quota
        self.assertRaises(engine.Pause, self.e.build, i)
        self.assertEqual(json.loads(self.s.idea(i["id"])["build"])["phase"], "review")
        self.e.build(self.e.next_build())
        self.assertEqual(self.s.idea(i["id"])["status"], "built")
        self.assertEqual(self.edits, [])

    def test_shipping_is_noticed_and_measured_after_14_days(self):
        i = self.accepted()
        self.s.update(i["id"], status="built")
        self.s.add_snapshot("demo", {"todo_count": 5}, {})
        base.git(self.up, "commit", "-q", "--allow-empty", "-m", "Merge (#4)\n\n* Add should add\n\n  CoFounder-Idea: %d" % i["id"])
        self.e.results(self.p)
        self.assertEqual((self.s.idea(i["id"])["status"], self.s.idea(i["id"])["baseline"]), ("shipped", 5))
        self.s.update(i["id"], shipped=ago(days=14)[:10])
        self.e.results(self.p)
        self.assertTrue(self.s.idea(i["id"])["outcome"].startswith("better"))

    def test_lessons_come_from_decisions_once(self):
        i = self.s.add_idea("demo", "x", idea())
        self.s.update(i, status="rejected", reason="too big")
        github.update(self.p)
        self.s.add_snapshot("demo", {}, {})
        self.e.do_learn(self.p, None)
        self.e.do_learn(self.p, None)
        self.assertEqual(len(self.prompts), 1)
        self.assertIn("too big", self.prompts[0])


def store_reader():
    return base.Store(os.path.join(base.HOME, "state.db"))


if __name__ == "__main__":
    unittest.main()
