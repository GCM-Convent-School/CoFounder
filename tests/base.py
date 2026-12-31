import atexit, os, shutil, subprocess, sys, tempfile
sys.dont_write_bytecode = True
os.makedirs(os.path.expanduser("~/.cache"), exist_ok=True)  # inside the home folder, like the real data
HOME = os.path.realpath(tempfile.mkdtemp(prefix="cofounder-test-", dir=os.path.expanduser("~/.cache")))
os.environ["COFOUNDER_HOME"] = HOME
os.environ.setdefault("COFOUNDER_PORT", "4791")
atexit.register(shutil.rmtree, HOME, True)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
from store import Store
import conf


def store():
    p = os.path.join(HOME, "state.db")
    for x in ("", "-wal", "-shm"):
        if os.path.exists(p + x):
            os.remove(p + x)
    return Store(p)


def project(s, slug="demo", **f):
    s.write("INSERT INTO projects(slug,name,repo,branch,private,send_ok,first_seen) VALUES(?,?,?,'main',0,1,?)", slug, slug.capitalize(), "o/" + slug, conf.now().isoformat())
    if f:
        s.set_project(slug, **f)
    return s.project(slug)


def idea(title="One thing", **kw):
    return dict(dict(title=title, kind="code", problem="p", evidence="e", proposal="do", source="", metric="todo_count", expected="-1", steps=[]), **kw)


def verdict(v="keep", impact=4, confidence=4, effort=2):
    return dict(verdict=v, check="checked", sharper="", impact=impact, confidence=confidence, effort=effort)


def git(cwd, *a):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"] + list(a), cwd=cwd, check=True, capture_output=True)


def make_repo(slug, files):
    """A tiny project with its own local 'GitHub'."""
    up, clone = os.path.join(HOME, "up", slug), os.path.join(HOME, "projects", slug)
    shutil.rmtree(up, True)
    shutil.rmtree(clone, True)
    for n, t in files.items():
        os.makedirs(os.path.dirname(os.path.join(up, n)), exist_ok=True)
        with open(os.path.join(up, n), "w") as f:
            f.write(t)
    git(up, "init", "-q", "-b", "main")
    git(up, "add", "-A")
    git(up, "commit", "-q", "-m", "start")
    os.makedirs(clone)
    git(clone, "clone", "-q", up, "repo")
    return up
