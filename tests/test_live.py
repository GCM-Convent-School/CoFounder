"""Conversations: a session that stays open, streaming, stopping, and coming back after a crash."""
import json, os, sys, time, unittest
import base
from base import idea, project, store
import agy, claude, github, live
from conf import read

SEEN = os.path.join(base.HOME, "seen.jsonl")


class Live(unittest.TestCase):
    def setUp(self):
        self.s = store()
        base.make_repo("demo", {"add.py": "x = 1\n", ".env": "KEY=abc"})
        self.p = project(self.s)
        self.i = self.s.add_idea("demo", "x", idea("Talk"))
        self.s.update(self.i, status="proposed")
        os.environ["FAKE_SEEN"] = SEEN
        open(SEEN, "w").close()
        self.saved = agy.chat_command, agy.weekly_quota
        agy.chat_command = lambda model: [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_chat.py")]
        agy.weekly_quota = lambda: 90
        self.hub = live.Hub()

    def tearDown(self):
        self.hub.close_all()
        agy.chat_command, agy.weekly_quota = self.saved
        self.s.close()

    def ask(self, text, key=None, wait=True):
        key = self.i if key is None else key
        self.assertTrue(self.hub.say(key, text, self.s))
        end = time.time() + 10
        while wait and self.hub.busy(key) and time.time() < end:
            time.sleep(0.02)
        return self.s.talk(key)[-1]

    def seen(self):
        return [json.loads(x) for x in read(SEEN).splitlines()]

    def test_one_session_answers_follow_ups_and_shows_its_steps(self):
        m = self.ask("Mail me at someone@real-school.in. Worth it?")
        self.assertEqual((m["who"], m["text"], json.loads(m["steps"]), m["offer"]), ("cofounder", "It adds numbers.", ["Reading add.py, lines 1 to 9"], ""))
        m = self.ask("decide")
        self.assertEqual((m["text"], m["offer"], m["note"]), ("It adds numbers.", "accept", "Only for phones."))
        self.assertEqual(self.s.idea(self.i)["status"], "proposed")  # talking changes nothing
        a, b = self.seen()
        self.assertEqual(a["pid"], b["pid"])
        self.assertNotIn("someone@real-school.in", a["text"])
        self.assertLess(len(b["text"]), len(a["text"]) / 2)
        self.assertFalse(os.path.exists(os.path.join(self.hub.sessions[self.i].view, ".env")))
        self.assertEqual(self.s.working(), [])

    def test_partner_and_chief_of_staff_can_each_run_on_claude(self):
        saved = claude.chat_command, claude.signed_in, claude.limits, claude.environment
        claude.environment = lambda: dict(os.environ)
        used, left = [], [70]
        claude.chat_command = lambda model: used.append(model) or [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_chat.py"), "claude"]
        claude.signed_in, claude.limits = (lambda: ""), (lambda: [["Current week (all models)", left[0], ""]])
        agy.weekly_quota = lambda: self.fail("Antigravity is not needed for this")
        try:
            self.s.set("set:model_talk", "opus"); self.s.set("set:model_desk", "sonnet")
            m = self.ask("decide")
            self.assertEqual((m["text"], json.loads(m["steps"]), m["offer"], m["note"]), ("It adds numbers.", ["Reading add.py"], "accept", "Only for phones."))
            self.ask("again"); self.assertEqual(len({x["pid"] for x in self.seen()}), 1)
            self.assertEqual(self.ask("What first?", key=0)["text"], "It adds numbers.")
            self.assertEqual(used, ["opus", "sonnet"])
            self.assertEqual({(r["engine"], r["model"], r["tokens"]) for r in self.s.rows("SELECT * FROM runs")}, {("claude", "opus", 7), ("claude", "sonnet", 7)})
            self.assertIn("Usage limit reached", self.ask("limit")["text"])
            left[0] = 5; self.s.set("limits:claude", "")
            self.assertIn("5%", self.ask("hello")["text"])
            self.s.set("set:model_talk", "gemini-helium-low"); agy.weekly_quota = lambda: 90
            self.assertEqual(self.ask("hello")["text"], "It adds numbers.")  # switching back keeps the conversation
            self.assertIn("decide", self.seen()[-1]["text"])
        finally:
            claude.chat_command, claude.signed_in, claude.limits, claude.environment = saved

    def test_claude_talks_without_being_able_to_change_anything(self):
        c = claude.chat_command("opus")
        self.assertEqual(c[c.index("--tools") + 1], "Read,Glob,Grep,WebSearch")
        self.assertEqual(c[c.index("--permission-mode") + 1], "default")
        self.assertIn("--restricted", c); self.assertIn("--strict-mcp-config", c)

    def test_stop_keeps_what_was_written_and_the_next_question_works(self):
        self.ask("slow", wait=False)
        end = time.time() + 5
        while self.hub.turns[self.i]["text"] != "It adds numbers." and time.time() < end:
            time.sleep(0.02)
        self.assertFalse(self.hub.say(self.i, "two at once", self.s))
        self.hub.stop(self.i)
        while self.hub.busy(self.i) and time.time() < end:
            time.sleep(0.02)
        self.assertIn("You stopped this answer", self.s.talk(self.i)[-1]["text"])
        self.assertEqual(self.ask("again")["text"], "It adds numbers.")

    def test_a_dead_session_is_replaced_without_losing_the_question(self):
        self.ask("hello")
        self.assertEqual(self.ask("die")["text"], "It adds numbers.")
        self.assertEqual(len({x["pid"] for x in self.seen()}), 2)
        self.assertIn("hello", self.seen()[-1]["text"])  # the new one is told what was said before

    def test_it_reads_up_while_you_type_and_says_nothing(self):
        self.hub.warm(self.i, read=True)
        end = time.time() + 10
        while not self.seen() and time.time() < end:
            time.sleep(0.02)
        self.assertEqual(self.ask("Worth it?")["text"], "It adds numbers.")
        a, b = self.seen()
        self.assertEqual(a["pid"], b["pid"])
        self.assertLess(len(b["text"]), len(a["text"]) / 2)
        self.assertEqual([m["who"] for m in self.s.talk(self.i)], ["you", "cofounder"])

    def test_private_code_and_low_quota_stop_it_before_it_starts(self):
        self.ask("hello")
        self.s.set_project("demo", send_ok=0)
        self.assertEqual(self.ask("hello")["who"], "error")
        self.assertEqual((len(self.seen()), self.hub.sessions), (1, {}))
        self.s.set_project("demo", send_ok=1)
        self.s.set("quota", "")
        agy.weekly_quota = lambda: 12
        self.assertIn("12%", self.ask("hello")["text"])
        self.assertEqual(len(self.seen()), 1)

    def test_the_desk_sees_open_ideas_but_not_private_ones(self):
        project(self.s, "hidden", send_ok=0)
        j = self.s.add_idea("hidden", "x", idea("Secret plan"))
        self.s.update(j, status="proposed")
        self.assertEqual(self.ask("What first?", key=0)["who"], "cofounder")
        text = self.seen()[-1]["text"]
        self.assertIn("accept %d" % self.i, text); self.assertIn("review demo", text)
        self.assertNotIn("Secret plan", text); self.assertNotIn("accept %d" % j, text)

    def test_buttons_are_hidden_while_written_and_only_real_ones_count(self):
        can = {"accept": 1, "later": 1, "review demo": 1}
        self.assertEqual(live.split_reply("Yes.\n\nBUTTON: accept\nNOTE: do\nit", can), ("Yes.", "accept", "do\nit"))
        self.assertEqual(live.split_reply("Yes.\nBUTTON: deploy\nNOTE: x", can), ("Yes.", "", ""))
        self.assertEqual(live.split_reply("Yes.\nBUTTON: accept", can), ("Yes.", "", ""))
        self.assertEqual(live.split_reply("Ok\nBUTTON: review demo", can)[1], "review demo")
        self.assertEqual([live.showable(x) for x in ("Yes.\nBUT", "Yes.\nBUTTON: a", "But no", "Yes")], ["Yes.\n", "Yes.", "But no", "Yes"])

    def test_too_many_sessions_close_the_oldest(self):
        for n in range(live.MOST + 1):
            j = self.s.add_idea("demo", "x", idea("Other %s" % (chr(97 + n) * 5)))
            self.s.update(j, status="proposed")
            self.ask("hi", key=j)
        self.assertEqual(len(self.hub.sessions), live.MOST)


if __name__ == "__main__":
    unittest.main()
