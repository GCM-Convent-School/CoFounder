import io
import datetime, json, os, unittest
import base, conf
from base import idea, project, store, verdict
import agy, claude, engine, github, sense
from conf import ago, plain_markdown, check_setting


class Core(unittest.TestCase):
    def setUp(self):
        self.s = store()

    def tearDown(self):
        self.s.close()

    def test_repeats_are_dropped_per_project(self):
        self.assertTrue(self.s.add_idea("a", "x", idea("Forgive spelling mistakes in search")))
        self.assertIsNone(self.s.add_idea("a", "x", idea("Search: forgive the spelling mistakes")))
        self.assertTrue(self.s.add_idea("b", "x", idea("Search: forgive the spelling mistakes")))

    def test_at_most_three_survive_and_scores_are_clamped(self):
        ids = [self.s.add_idea("a", "x", idea(t)) for t in ("red fox", "blue whale", "green tea", "old clock", "tall tree")]
        v = {i: verdict(impact=n + 1) for n, i in enumerate(ids[:4])}
        v[ids[4]] = verdict("kill", impact=9, effort=0)
        self.s.judge(v, 3)
        self.assertEqual([self.s.idea(i)["status"] for i in ids], ["parked", "proposed", "proposed", "proposed", "killed"])
        self.assertEqual(self.s.idea(ids[4])["score"], 20.0)

    def test_every_project_gets_its_turn(self):
        """Nine projects, one a day: the most active first, and nobody starves."""
        for n in range(9):
            project(self.s, "p%d" % n, commits=100 - n, first_seen="2026-01-01T00:00:00")
        seen, last = [], {}
        for d in range(45):
            t = datetime.datetime(2026, 1, 1, 12) + datetime.timedelta(days=d)
            q = engine.due(self.s, t)
            if q:
                self.s.set_project(q[0], reviewed=t.isoformat())
                if q[0] in last:
                    self.assertTrue(7 <= d - last[q[0]] <= 14, (q[0], d, last))
                last[q[0]] = d
                seen.append(q[0])
        self.assertEqual(seen[:3], ["p0", "p1", "p2"])
        self.assertEqual(len(set(seen[:14])), 9)

    def test_off_and_unapproved_private_projects_wait(self):
        project(self.s, "a", enabled=0); project(self.s, "b", send_ok=0); project(self.s, "c")
        self.assertEqual(engine.due(self.s), ["c"])

    def test_which_repos_count_as_projects(self):
        r = lambda n, fork=False, parent=None: {"nameWithOwner": n, "isFork": fork, "isArchived": False, "parent": parent}
        up = {"name": "x", "owner": {"login": "GCM-Convent-School"}}
        repos = [r("GCM-Convent-School/x"), r("modidiviyansh/x", True, up), r("GCM-Convent-School/y", True, {"name": "y", "owner": {"login": "someone"}}),
                 r("modidiviyansh/quiet"), r("someone/z")]
        counts = {"GCM-Convent-School/x": 3, "modidiviyansh/x": 3, "GCM-Convent-School/y": 1, "modidiviyansh/quiet": 0, "someone/z": 5}
        self.assertEqual([x["nameWithOwner"] for x in github.choose(repos, counts)], ["GCM-Convent-School/x", "GCM-Convent-School/y"])

    def test_outcome_knows_which_direction_is_good(self):
        p = project(self.s)
        o = lambda k, a, b: sense.outcome(p, {"metric": k, "baseline": a, "expected": "x"}, b, 14).split()[0]
        self.assertEqual([o("todo_count", 3, 1), o("site_up", 1, 0), o("todo_count", 5, 5), o("todo_count", 5, None), o("by_hand", None, None)],
                         ["better:", "worse:", "unchanged:", "unknown:", "check"])

    def test_ideas_can_only_promise_numbers_that_were_measured(self):
        self.assertEqual(sense.allowed(project(self.s), {"metrics": {"todo_count": 1, "round_trip_ms": 9, "code_lines": 5}}), ["todo_count", "by_hand"])

    def test_agy_answers(self):
        self.assertEqual(agy.parse_usage("G\tWeekly Limit Remaining\t100%\tx\nO\tWeekly Limit Remaining\t37%\tx"), 37)
        self.assertIsNone(agy.parse_usage(""))
        self.assertIn("verify", agy.needs_person("Error: Eligibility check failed: not eligible. Verify your account to continue."))

    def test_when_a_limit_is_full_again(self):
        at = lambda h, f="%b %-d at %-I:%M%p": (conf.now() + datetime.timedelta(hours=h)).strftime(f)
        self.assertEqual(conf.moment("nonsense"), "")
        d = (conf.now() + datetime.timedelta(hours=3)).replace(second=0)
        self.assertEqual({conf.moment(at(3)), conf.moment(at(3, "%-d %b, %H:%M"))}, {d.isoformat()})
        said = lambda *rows: (self.s.set("limits:claude", json.dumps(rows)), [bool(engine.spent(self.s, m)) for m in ("opus", "sonnet")])[1]
        self.s.set("quota_at:claude", conf.now().isoformat())
        self.assertEqual(said(["Current week (all models)", 60, at(3)], ["Current week (Opus)", 0, at(3)]), [True, False])
        self.assertEqual(said(["Current session", 0, at(3)]), [True, True])
        self.assertEqual(said(["Current session", 0, at(-1)]), [False, False])

    def test_low_or_unknown_quota_stops_agents(self):
        e, real = engine.Engine(self.s, forced=True), agy.weekly_quota
        try:
            for left, ok in ((40, True), (39, False), (None, False)):
                agy.weekly_quota, e.quota_at = (lambda left=left: left), None
                if ok:
                    e.need_agy()
                else:
                    self.assertRaises(engine.Pause, e.need_agy)
        finally:
            agy.weekly_quota = real

    def test_no_agent_gets_shell_mcp_or_skipped_permissions(self):
        seen = {}

        class P:
            pid, returncode = 0, 0

            def __init__(self, cmd, **kw):
                seen.update(cmd=cmd, stdin=kw["stdin"])
                self.stdout = io.StringIO('agy: hint\n{"event":"result","result":{"status":"SUCCESS","structured_output":{"a":1}}}\n')

            def wait(self, *a):
                return 0
            poll = wait
        real = agy.subprocess.Popen, agy.binary
        agy.subprocess.Popen, agy.binary = P, lambda: "agy"
        try:
            self.assertEqual(agy.run("x", "m", ".", {})[0], {"a": 1})
            chat = agy.chat_command("m")
        finally:
            agy.subprocess.Popen, agy.binary = real
        for cmd in (seen["cmd"], chat):
            rules = cmd[cmd.index("--settings") + 1]
            for x in ("command(*)", "mcp(*)", "write_file(*)"):
                self.assertIn(x, rules)
            self.assertIn("--sandbox", cmd)
        self.assertEqual(seen["stdin"], agy.subprocess.DEVNULL)
        c = claude.command("opus")
        self.assertEqual(c[c.index("--tools") + 1], "Read,Edit,Write,Glob,Grep")
        self.assertIn("--strict-mcp-config", c)
        self.assertFalse([x for x in c + chat + seen["cmd"] if "dangerously" in x or "bypass" in x])

    def test_a_build_may_write_in_one_folder_only(self):
        d = os.path.realpath("/tmp")
        rules = json.loads(agy.settings(d))["permissions"]
        self.assertEqual(rules, {"allow": ["write_file(%s)" % d], "deny": ["command(*)", "mcp(*)"]})
        self.assertNotIn("allow", json.loads(agy.settings())["permissions"])

    def test_limits_of_both_engines_are_read(self):
        found = agy.parse_limits("Gemini Models\tWeekly Limit Remaining\t95%\t2027-01-05T17:27:25Z\nGemini Models\tFive Hour Limit Remaining\t80%\t\n")
        self.assertEqual([x[:2] for x in found], [["Gemini Models Weekly", 95], ["Gemini Models Five Hour", 80]])
        self.assertTrue(found[0][2])
        self.assertEqual(claude.parse_limits("Current session: 5% used · resets Jan 2 at 11:40am (Asia/Calcutta)\nCurrent week (all models): 57% used · resets Jan 4 at 12:30am (Asia/Calcutta)\n\nLast 24h · 420 requests"),
                         [["Current session", 95, "Jan 2 at 11:40am"], ["Current week (all models)", 43, "Jan 4 at 12:30am"]])

    def test_markdown_is_unwrapped(self):
        for t in ("- a", "```markdown\n- a\n```", '```json\n{"lessons": "- a"}\n```', '{"x": "- a"}'):
            self.assertEqual(plain_markdown(t), "- a")
        self.assertEqual(plain_markdown("{not json"), "{not json")

    def test_prompts_have_no_empty_places(self):
        self.assertNotIn("{{", agy.prompt("common", name="a", about="b"))
        self.assertIn("{{about}}", agy.prompt("common", name="{{about}}", about="b"))  # values are not templates
        for a in engine.AGENTS:
            self.assertNotIn("{{", agy.prompt(a, division="a", focus="b", max_lines=5, offers="- none"))

    def test_settings_refuse_nonsense(self):
        for k, v in (("agy_min_quota", "96"), ("builds_per_day", "11"), ("builder", "Cursor"), ("ideas_per_project", "4"), ("report_day", "Someday"), ("model_scan", "a b"), ("model_scan", "--x")):
            self.assertRaises(ValueError, check_setting, k, v)
        self.assertEqual(check_setting("idle_minutes", " 15 "), 15)
        self.assertEqual((check_setting("agy_min_quota", "0"), check_setting("claude_min_quota", "0")), (0, 0))

    def test_report_is_one_task_listing_every_project(self):
        project(self.s, "a"); project(self.s, "b")
        for x in "ab":
            self.s.write("INSERT INTO reviews(project,started,finished,status) VALUES(?,?,?,'done')", x, ago(hours=1), ago())
        i = self.s.add_idea("a", "x", idea("Fix [it]")); self.s.judge({i: verdict()}, 3)
        self.assertTrue(engine.write_report(self.s, "2026-12-28"))
        r = self.s.rows("SELECT * FROM reports")
        self.assertEqual(len(r), 1)
        self.assertIn("1 improvement to decide", r[0]["title"])
        self.assertIn("[Fix it](http://127.0.0.1:%d/idea/%d)" % (engine.PORT, i), r[0]["body"])
        self.assertIn("**B**\n- Nothing new worth", r[0]["body"])
        self.assertFalse(engine.write_report(self.s, "2027-01-04"))  # nothing new since

    def test_report_can_be_rewritten_until_it_is_sent(self):
        review = lambda x: self.s.write("INSERT INTO reviews(project,started,finished,status) VALUES(?,?,?,'done')", x, ago(), ago())
        project(self.s, "a"); project(self.s, "b"); project(self.s, "c")
        review("a"); engine.write_report(self.s, "2026-12-28")
        review("a"); review("b"); self.assertTrue(engine.write_report(self.s, "2026-12-28", again=True))
        r = self.s.rows("SELECT * FROM reports")
        self.assertEqual(r[0]["body"].count("**A**"), 1)
        self.assertEqual((len(r), "**A**" in r[0]["body"], "**B**" in r[0]["body"]), (1, True, True))
        for status in ("sending", "sent"):
            self.s.write("UPDATE reports SET status=?", status)
            review("c"); self.assertFalse(engine.write_report(self.s, "2026-12-28", again=True))
            self.assertEqual(self.s.one("SELECT body FROM reports")["body"], r[0]["body"])

    def test_unclear_answer_never_posts_twice(self):
        import updesk
        project(self.s, "a"); self.s.write("INSERT INTO reviews(project,started,finished,status) VALUES('a',?,?,'done')", ago(), ago())
        self.s.set("updesk_ok", "1")
        posts, e = [], engine.Engine(self.s, forced=True)

        def post(*a):
            posts.append(a)
            raise updesk.Unsure("gone")
        real = updesk.post, updesk.find
        updesk.post, updesk.find = post, lambda *a: True
        try:
            e.report(); self.s.set("updesk_next", ""); e.report(); e.report()
        finally:
            updesk.post, updesk.find = real
        self.assertEqual((len(posts), self.s.one("SELECT status FROM reports")["status"]), (1, "sent"))


if __name__ == "__main__":
    unittest.main()
