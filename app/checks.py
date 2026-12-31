"""Runs a project's own checks on code that may have been written by a model: in the macOS sandbox, offline, away from the home folder."""
import concurrent.futures as cf
import hashlib
import json
import os
import re
import shutil

from conf import PATH, path, read, save, sh

SKIP = {"node_modules", ".git", "vendor", "dist", "build", ".next"}
SCRIPTS = ("typecheck", "lint", "test", "build")


ABOVE = ("package.json", "browserslist", ".browserslistrc", ".cssnanorc", ".cssnanorc.json", ".cssnanorc.yaml", ".cssnanorc.yml", ".cssnanorc.js", ".cssnanorc.cjs",
         "cssnano.config.js", "cssnano.config.cjs", "babel.config.js", ".babelrc", ".postcssrc", "postcss.config.js", "tsconfig.json", "node_modules")


def profile(readable, writable):
    """No internet (test servers on this Mac stay possible, and macOS cannot single out ports, so the dashboard has its own sign-in). Nothing readable under /Users except `readable`, and writing only in `writable`. The last matching rule wins."""
    q = lambda p: '"%s"' % os.path.realpath(p).replace("\\", "\\\\").replace('"', '\\"')
    subs = lambda ps: " ".join("(subpath %s)" % q(p) for p in ps)
    parents = set()  # node and go look at each parent folder of the project
    for p in list(readable) + list(writable):
        p = os.path.realpath(p)
        while p != "/":
            p = os.path.dirname(p)
            parents.add(p)
    return "\n".join([
        "(version 1)", "(allow default)",
        "(deny network*)", '(allow network-bind network-inbound (local ip "localhost:*"))', '(allow network-outbound (remote ip "localhost:*"))',
        '(deny file-read* (subpath "/Users") (subpath "/Volumes") (subpath "/private/var/folders") (subpath "/private/tmp") (subpath "/Library/Keychains"))',
        "(allow file-read* %s)" % subs(list(readable) + list(writable)),
        # pytest lists the folder above the project; that shows names only
        "(allow file-read-data %s)" % " ".join("(literal %s)" % q(os.path.dirname(os.path.realpath(p))) for p in writable[:1]),
        "(allow file-read-metadata %s)" % " ".join("(literal %s)" % q(p) for p in sorted(parents)),
        # JavaScript tools look for their settings in every folder above. "Not there" is fine for them, "forbidden" is a crash.
        "(allow file-read-metadata file-read-data %s)" % " ".join("(literal %s)" % q(os.path.join(p, f)) for p in sorted(parents) for f in ABOVE),
        "(deny file-write*)", '(allow file-write* %s (literal "/dev/null") (literal "/dev/zero") (literal "/dev/dtracehelper") (literal "/dev/tty"))' % subs(writable),
        # Ways to ask some other, unsandboxed program to do the work.
        "(deny appleevent-send)", "(deny job-creation)", "(deny process-info* (target others))", "(deny signal (target others))",
        "(deny mach-lookup %s)" % " ".join('(global-name "%s")' % n for n in (
            "com.apple.coreservices.launchservicesd", "com.apple.coreservices.appleevents", "com.apple.lsd.open", "com.apple.lsd.mapdb",
            "com.apple.SecurityServer", "com.apple.securityd.xpc", "com.apple.secd", "com.apple.pasteboard.1", "com.apple.windowserver.active",
            "com.apple.xpc.launchd.domain.user", "com.apple.dnssd.service")),
        "(deny process-exec %s)" % " ".join('(literal "%s")' % p for p in (
            "/usr/bin/open", "/usr/bin/osascript", "/bin/launchctl", "/usr/bin/security", "/usr/bin/ssh", "/usr/bin/sudo", "/usr/bin/crontab", "/usr/bin/at")),
    ])


def environment(tmp):
    return {"PATH": path("cache", "bin") + ":/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin", "HOME": os.path.join(tmp, "home"), "TMPDIR": tmp, "LANG": "en_US.UTF-8", "CI": "1",
            "GOCACHE": path("cache", "go"), "GOMODCACHE": path("cache", "gomod"), "GOPROXY": "off", "GOTELEMETRY": "off",
            "GOFLAGS": "-mod=readonly -buildvcs=false", "npm_config_update_notifier": "false",
            "npm_config_cache": os.path.join(tmp, "npm"), "PYTHONPYCACHEPREFIX": os.path.join(tmp, "pyc"), "PYTHONDONTWRITEBYTECODE": "1",
            "NO_COLOR": "1", "BROWSERSLIST_IGNORE_OLD_DATA": "1", "DISABLE_ESLINT_PLUGIN": "false"}


def units(tree):
    """The parts of a repository that can be checked: [{kind, dir}]"""
    out = []
    for root, dirs, files in os.walk(tree):
        rel = os.path.relpath(root, tree)
        dirs[:] = sorted(d for d in dirs if d not in SKIP and not d.startswith("."))
        if rel.count(os.sep) >= 3:
            dirs[:] = []
        if "go.mod" in files:
            out.append({"kind": "go", "dir": rel})
        if "package.json" in files:
            pm = next((p for f, p in (("pnpm-lock.yaml", "pnpm"), ("package-lock.json", "npm")) if f in files), None)
            if pm:  # packages without their own lock file belong to the workspace above them
                out.append({"kind": pm, "dir": rel})
    py = [f for f in python_files(tree)]
    if py:
        out.append({"kind": "python", "dir": "."})
    return out


def python_files(tree):
    out = []
    for root, dirs, files in os.walk(tree):
        dirs[:] = sorted(d for d in dirs if d not in SKIP and not d.startswith("."))
        out += [os.path.relpath(os.path.join(root, f), tree) for f in files if f.endswith(".py")]
    return sorted(out)


def scripts(folder):
    try:
        found = json.loads(read(os.path.join(folder, "package.json"))).get("scripts") or {}
    except ValueError:
        return []
    return [s for s in SCRIPTS if s in found and "no test specified" not in found[s]]


def jobs(tree, venv):
    """[(name, folder, command)] for everything this project can check about itself."""
    out = []
    for u in units(tree):
        d, label = os.path.join(tree, u["dir"]), "" if u["dir"] == "." else " (%s)" % u["dir"]
        if u["kind"] == "go":
            out += [("go vet" + label, d, ["go", "vet", "./..."]), ("go build" + label, d, ["go", "build", "./..."]),
                    ("go test" + label, d, ["go", "test", "-count=1", "./..."])]
        elif u["kind"] in ("npm", "pnpm"):
            run = [u["kind"], "run", "--silent"]
            out += [("%s%s" % (s, label), d, run + [s]) for s in scripts(d)]
        else:
            py = os.path.join(venv, "bin", "python")
            files = python_files(tree)
            out.append(("python syntax", tree, [py, "-c", "import sys\nfor f in sys.argv[1:]: compile(open(f,encoding='utf-8').read(),f,'exec')"] + files))
            if any(re.search(r"(^|/)(test_[^/]*|[^/]*_test)\.py$", f) for f in files):
                out.append(("python tests", tree, [py, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider"]))
    return out


def fetch_dependencies(tree, venv):
    """Downloads toolchains and packages with the internet on, before the sandbox. Install scripts never run. Returns problems."""
    env = dict(os.environ, PATH=PATH, GOMODCACHE=path("cache", "gomod"), GOCACHE=path("cache", "go"), GOFLAGS="-mod=readonly",
               npm_config_cache=path("cache", "npm"), CI="1")
    bad = []
    for u in units(tree):
        d = os.path.join(tree, u["dir"])
        if u["kind"] == "go":
            code, out = sh(["go", "mod", "download"], d, 420, env)
        elif u["kind"] == "python":
            reqs = [os.path.join(r, f) for r, ds, fs in os.walk(tree) if not SKIP & set(r.split(os.sep)) for f in fs if f == "requirements.txt"]
            mark = hashlib.sha256("".join(read(r) for r in reqs).encode()).hexdigest()
            if read(os.path.join(venv, "ready")) == mark:
                continue
            uv = shutil.which("uv", path=PATH)
            base = "/opt/homebrew/bin/python3" if os.path.exists("/opt/homebrew/bin/python3") else "/usr/bin/python3"
            env["UV_CACHE_DIR"] = path("cache", "uv")
            code, out = sh([uv, "venv", "-q", "--clear", "--python", base, venv], tree, 120, env)
            if not code:
                args = [a for r in reqs for a in ("-r", r)]
                # Wheels only: building a source package would run its code outside the sandbox.
                code, out = sh([uv, "pip", "install", "-q", "--only-binary", ":all:", "--python", os.path.join(venv, "bin", "python"), "pytest"] + args, tree, 420, env)
                if code:  # keep the test runner, so tests that need none of the missing packages still run
                    sh([uv, "pip", "install", "-q", "--only-binary", ":all:", "--python", os.path.join(venv, "bin", "python"), "pytest"], tree, 120, env)
                save(os.path.join(venv, "ready"), mark)
        else:
            lock = os.path.join(d, "package-lock.json" if u["kind"] == "npm" else "pnpm-lock.yaml")
            mark = hashlib.sha256((read(lock) + read(os.path.join(d, "package.json"))).encode()).hexdigest()
            ready = os.path.join(d, "node_modules", ".cofounder")
            if read(ready) == mark:
                continue
            cmd = ["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund", "--loglevel=error"] if u["kind"] == "npm" else \
                  ["pnpm", "install", "--frozen-lockfile", "--ignore-scripts", "--reporter=silent", "--store-dir", path("cache", "pnpm")]
            code, out = sh(cmd, d, 600, env)
            if not code:
                save(ready, mark)
        if code:
            bad.append("could not fetch packages for %s: %s" % (u["dir"], out[-300:]))
    return bad


def share_dependencies(source, tree):
    """Gives a build tree its own copy of the downloaded packages. APFS clones, so it costs almost no disk."""
    for root, dirs, _ in os.walk(source):
        if ".git" in dirs:
            dirs.remove(".git")
        if "node_modules" in dirs:
            dirs.remove("node_modules")
            out = os.path.join(tree, os.path.relpath(root, source), "node_modules")
            if os.path.isdir(os.path.dirname(out)) and not os.path.lexists(out):
                code, msg = sh(["cp", "-RcP", os.path.join(root, "node_modules"), out], timeout=300)
                if code:
                    raise RuntimeError("copying packages: " + msg[-200:])


def pnpm_shim():
    """pnpm lives in the home folder, which the sandbox hides, so scripts reach it through a small launcher."""
    real = shutil.which("pnpm", path=PATH)
    if not real:
        return ""
    real, shim = os.path.realpath(real), path("cache", "bin", "pnpm")
    text = '#!/bin/sh\nexec %s"%s" "$@"\n' % ("node " if real.endswith((".js", ".cjs", ".mjs")) else "", real)
    if read(shim) != text:
        save(shim, text, 0o755)
    return real


def cannot_run(output):
    """True when a check failed because of this sandbox, not because of the code: no database, no network, a missing tool."""
    return bool(re.search(r"ECONNREFUSED|ENOTFOUND|EAI_AGAIN|not reachable|connection refused|no such host|command not found|Operation not permitted"
                          r"|Cannot find native binding|Cannot find module '@[\w-]+/[\w-]*(darwin|binding)|timed out after|No module named|No tests? (files )?found", output, re.I))


def sandboxed(cmd, cwd, tree, project_dir, timeout=420):
    tmp = os.path.join(project_dir, "tmp")
    os.makedirs(os.path.join(tmp, "home"), exist_ok=True)
    for c in ("go", "gomod"):
        os.makedirs(path("cache", c), exist_ok=True)
    pnpm = pnpm_shim()
    readable = [os.path.join(project_dir, "repo", ".git"), os.path.join(project_dir, "venv"), path("cache", "gomod")]
    if pnpm:
        readable += [path("cache", "bin"), os.path.dirname(os.path.dirname(pnpm))]
    prof = profile(readable, [tree, tmp, path("cache", "go")])
    return sh(["/usr/bin/sandbox-exec", "-p", prof] + cmd, cwd, timeout, environment(os.path.realpath(tmp)))


def run(tree, project_dir):
    """{check name: '' when it passed, otherwise the end of its output}"""
    def one(job):
        name, cwd, cmd = job
        code, out = sandboxed(cmd, cwd, tree, project_dir)
        return name, "" if code == 0 else (out[-4000:] or "exit code %d" % code)

    with cf.ThreadPoolExecutor(3) as ex:
        result = dict(ex.map(one, jobs(tree, os.path.join(project_dir, "venv"))))
    shutil.rmtree(os.path.join(project_dir, "tmp"), ignore_errors=True)
    return result
