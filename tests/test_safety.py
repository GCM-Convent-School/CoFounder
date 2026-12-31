import concurrent.futures as cf
import os, shutil, unittest
import base
import checks, engine, safe
from conf import path, read, save


class Safety(unittest.TestCase):
    def test_withheld_files(self):
        bad = {".env": "A=1", ".env.example": "A=", "a/service-account.json": "{}", "x.db": "", "list.csv": "a,b", "data/people.json": "[]", "k.pem": "", "seed.sql": "",
               "a.js": 'const apiKey = "a8Fk29dLs02mXq7Zp4Tn"', "b.go": "-----BEGIN RSA PRIVATE KEY-----", "c.md": "postgres://u:hunter22xx@db.example.net/x",
               "d.ts": "\n".join("981%07d" % (n * 1234567 % 9999999) for n in range(1, 7)), "e.sql": "\n".join("(%d, 'Name %d', 'x')," % (n, n) for n in range(50))}
        for n, t in bad.items():
            self.assertTrue(safe.why_withheld(n, t.encode()), n)
        for n, t in {"main.go": "package main", "a.sql": "CREATE TABLE a(b int);", "auth.js": "const token = process.env.TOKEN; let password = 'change-me-please-now'", "Dockerfile": "FROM x"}.items():
            self.assertEqual(safe.why_withheld(n, t.encode()), "", n)

    def test_contact_details_are_masked_and_come_back(self):
        t, m = 'call("98123 40567"); mail("ravi@school.in"); img("logo@2x.png")', {}
        hidden = safe.mask(t, m)
        self.assertNotIn("40567", hidden); self.assertNotIn("ravi", hidden); self.assertIn("logo@2x.png", hidden)
        self.assertEqual(safe.unmask(hidden, m), t)

    def roundtrip(self, change):
        tree, view = path("t"), path("v")
        shutil.rmtree(tree, True)
        for n, t in {"a.js": "old ravi@school.in", ".env": "KEY=1", "gone.js": "x"}.items():
            save(os.path.join(tree, n), t)
        masks = {}
        held = safe.make_view(tree, ["a.js", ".env", "gone.js"], view, masks)
        files = safe.files_in(view)
        change(view)
        safe.take_back(view, tree, files, held, masks)
        return tree

    def test_builder_edits_come_back_and_private_files_stay(self):
        def change(v):
            save(v + "/a.js", read(v + "/a.js").replace("old", "new"))
            os.remove(v + "/gone.js")
        tree = self.roundtrip(change)
        self.assertEqual(read(tree + "/a.js"), "new ravi@school.in")
        self.assertEqual(read(tree + "/.env"), "KEY=1")
        self.assertFalse(os.path.exists(tree + "/gone.js"))

    def test_builder_cannot_overwrite_hidden_files_or_use_links(self):
        self.assertRaises(safe.Refused, self.roundtrip, lambda v: save(v + "/.env", "KEY=2"))
        self.assertRaises(safe.Refused, self.roundtrip, lambda v: os.symlink("/etc/hosts", v + "/b.js"))

    def test_forbidden_changes(self):
        self.assertEqual(engine.judge_change([["10", "2", "server.go"], ["8", "0", "api_test.go"]], []), [])
        for bad in ("go.mod", "web/package.json", ".env", "x/.env.local", "deploy/x.service", ".github/workflows/a.yml", "x.db", "credentials.json", "Dockerfile", "CLAUDE.md", "requirements.txt", "docker-compose.yml"):
            self.assertTrue(engine.judge_change([["1", "0", bad]], []), bad)
        for stat, gone, added in (([["1", "5", "api_test.go"]], [], ""), ([["0", "9", "a.test.ts"]], ["a.test.ts"], ""), ([["601", "0", "db.go"]], [], ""), ([], [], ""),
                                  ([["-", "-", "a.png"]], [], ""), ([["2", "0", "a.test.ts"]], [], "  it.skip('x')"), ([["1", "0", "a.js"]], [], 'token = "a8Fk29dLs02mXq7Zp4Tn"')):
            self.assertTrue(engine.judge_change(stat, gone, added), (stat, added))

    def test_sandbox_walls(self):
        """The real macOS sandbox: no internet, no home folder, no dashboard, no asking other programs."""
        pd = path("projects", "box")
        tree = os.path.join(pd, "repo")
        os.makedirs(tree, exist_ok=True)
        run = lambda *c: checks.sandboxed(list(c), tree, tree, pd, 25)
        self.assertEqual(run("/bin/sh", "-c", "echo hi > a && cat a && echo x > $TMPDIR/b"), (0, "hi"))
        # a test server on this Mac still works
        local = "import socket;s=socket.socket();s.bind(('127.0.0.1',0));s.listen();c=socket.create_connection(s.getsockname());print('up')"
        self.assertTrue(run("/usr/bin/python3", "-c", local)[1].endswith("up"))
        save(path("secret.txt"), "hidden")
        for c in (["/bin/cat", path("secret.txt")], ["/bin/ls", os.path.expanduser("~")], ["/bin/cat", os.path.expanduser("~/.gitconfig")], ["/bin/ls", os.path.expanduser("~/.claude")],
                  ["/usr/bin/touch", path("evil")], ["/usr/bin/touch", "/tmp/cofounder-evil"], ["/usr/bin/curl", "-sm5", "https://example.com"], ["/usr/bin/curl", "-sm5", "http://1.1.1.1"], ["/usr/bin/curl", "-sm5", "http://[2606:4700:4700::1111]"], ["/usr/bin/dig", "+time=2", "+tries=1", "@1.1.1.1", "example.com"],
                  ["/usr/bin/open", "https://example.com"], ["/bin/launchctl", "list"], ["/usr/bin/osascript", "-e", "1"],
                  ["/usr/bin/security", "list-keychains"]):
            self.assertNotEqual(run(*c)[0], 0, c)

    def test_writers_at_the_same_time_do_not_collide(self):
        with cf.ThreadPoolExecutor(8) as ex:
            list(ex.map(lambda n: save(path("same"), "x"), range(400)))
        self.assertEqual([f for f in os.listdir(path()) if f.endswith(".tmp")], [])

    def test_environment_failures_are_not_code_failures(self):
        self.assertTrue(checks.cannot_run("connect ECONNREFUSED 127.0.0.1:54329"))
        self.assertFalse(checks.cannot_run("--- FAIL: TestSearch (0.01s)\n got 3 want 4"))


if __name__ == "__main__":
    unittest.main()
