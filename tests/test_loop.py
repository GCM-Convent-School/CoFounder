"""The whole review and build loop with stand-in models and a tiny real project."""
import json, os, unittest
import base
from base import idea, project, store, verdict
import agy, claude, checks, engine, github, sense
from conf import ago, now, read, save

FILES = {"add.py": "def add(a, b):\n    return a - b\n", "test_add.py": "from add import add\n\ndef test_zero():\n    assert add(0, 0) == 0\n", "README.md": "Adds numbers"}


class Loop(unittest.TestCase):
    def setUp(self):
        self.s = store()
        self.up = base.make_repo("demo", FILES)
        self.p = project(self.s)
        self.saved = [(m, n, getattr(m, n)) for m, n in ((agy, "run"), (agy, "weekly_quota"), (claude, "run"), (claude, "signed_in"), (github, "gh"),
                                                        (checks, "run"), (checks, "fetch_dependencies"), (engine, "why_wait"), (sense, "main_checks"))]
        agy.weekly_quota, claude.signed_in = lambda: 90, lambda: ""
        github.gh, checks.fetch_dependencies = lambda *a: "2", lambda *a: []
        engine.Engine.notify = lambda self, t: None
        self.prompts, self.strict, self.approve, self.gain, self.reply = [], False, [True], "Less typing", {}
        agy.run, claude.run = self.agy, self.claude
        checks.run = lambda tree, pd: {"tests": "" if "a + b" in read(tree + "/add.py") or not self.strict else "assert -1 == 3"}
        self.fix = lambda d: save(d + "/add.py", "def add(a, b):\n    return a + b\n")
        self.edits = [self.fix]
        self.e = engine.Engine(self.s, forced=True)

    def tearDown(self):
        for m, n, f in self.saved:
            setattr(m, n, f)
        self.s.close()

    def agy(self, text, model, cwd, schema, minutes=15):
        self.prompts.append(text)
        keys, info = set(schema["properties"]), {"tokens": 10, "secs": 1}
        if "reply" in keys:
            return self.reply, info
        if "ideas" in keys and "gain" in schema["properties"]["ideas"]["items"]["properties"]:
            s = store_reader()
            ids = [i["id"] for i in s.ideas("proposed", "approved")]
            s.close()
            return {"ideas": [dict(id=i, pitch="Short", gain=self.gain, today="t", plan="pl", doubt="d") for i in ids]}, info
        if "ideas" in keys:
            return {"ideas": [idea("Idea %s %d" % (os.urandom(3).hex(), n)) for n in range(2)]}, info
        if "verdicts" in keys:
            s = store_reader()
            ids = [i["id"] for i in s.ideas("new")]
            s.close()
            return {"verdicts": [dict(verdict(), id=i) for i in ids], "note": "Do this."}, info
        if "approve" in keys:
            ok = self.approve.pop(0)
            return {"approve": ok, "problems": [] if ok else ["add.py:2 wrong"]}, info
        return {"markdown": "```markdown\n- text\n```"}, info

    def claude(self, text, model, cwd, minutes=25):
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

    def test_talking_only_adds_messages(self):
        i = self.s.add_idea("demo", "x", idea("Talk"))
        self.s.update(i, status="proposed", reason="")
        self.s.say(i, "you", "Mail me at someone@real-school.in. Is it worth it?")
        self.reply = {"reply": "Yes.", "offer": "accept", "note": "Only for phones."}
        self.e.answer(self.s.idea(i))
        m = self.s.talk(i)[-1]
        self.assertEqual((m["who"], m["text"], m["offer"], m["note"]), ("cofounder", "Yes.", "accept", "Only for phones."))
        self.assertEqual(self.s.idea(i)["status"], "proposed")
        self.assertIn("Is it worth it?", self.prompts[-1])
        self.assertNotIn("someone@real-school.in", self.prompts[-1])
        self.assertFalse(os.path.exists(github.folder(self.p, "talk-%d" % i)))
        n = len(self.prompts)
        self.e.answer(self.s.idea(i))  # nothing new was said
        self.assertEqual(len(self.prompts), n)
        self.s.say(i, "you", "Fix it then")
        self.reply = {"reply": "No.", "offer": "fix", "note": "x"}  # there is no build to fix
        self.e.answer(self.s.idea(i))
        self.assertEqual(self.s.talk(i)[-1]["offer"], "")
        self.s.set_project("demo", send_ok=0)
        self.s.say(i, "you", "And now?")
        n = len(self.prompts)
        self.e.answer(self.s.idea(i))
        self.assertEqual((self.s.talk(i)[-1]["who"], len(self.prompts)), ("error", n))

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
        project(self.s, "other", commits=-1)
        self.e.review(self.e.open_review())
        self.assertIsNone(self.e.open_review())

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
