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
        c.srv = web.http.server.ThreadingHTTPServer(("127.0.0.1", PORT), web.Handler)
        threading.Thread(target=c.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(c):
        c.srv.shutdown()
        c.srv.server_close()

    def setUp(self):
        self.s = web.Store(web.path("state.db"))
        for t in ("projects", "ideas", "runs", "kv", "reviews", "reports", "remarks"):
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
        for u in ("/", "/projects", "/project/demo", "/idea/%d" % self.i, "/builds", "/report", "/agents", "/log", "/settings"):
            st, body, r = self.req("GET", u)
            self.assertEqual(st, 200, u)
            self.assertNotIn("<script", body)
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

    def test_fixing_needs_a_tick(self):
        self.s.update(self.i, status="built", branch="", found='["<b>one</b>"]')
        body = self.req("GET", "/idea/%d" % self.i)[1]
        self.assertIn("&lt;b&gt;one", body); self.assertIn('name="f0"', body)
        self.assertEqual(self.req("POST", "/idea/%d/fix" % self.i, {})[0], 400)
        self.assertEqual(self.s.idea(self.i)["status"], "built")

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
