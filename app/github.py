"""Finds projects and keeps CoFounder's own clones up to date. Reads GitHub, never writes to it."""
import json
import os
import re

import checks
from conf import ME, OWNERS, PATH, now, ago, path, sh


def gh(*args):
    code, out = sh(["gh"] + list(args), timeout=90, env=dict(os.environ, PATH=PATH, GH_PROMPT_DISABLED="1", NO_COLOR="1"))
    if code:
        raise RuntimeError("gh %s: %s" % (args[0], out[-300:]))
    return out


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def choose(repos, commits):
    """repos: what gh lists. commits: {repo: my commits in the window}. Drops quiet repos and forks of a repo that is already in."""
    mine = [r for r in repos if commits.get(r["nameWithOwner"]) and not r["isArchived"] and r["nameWithOwner"].split("/")[0].lower() in [o.lower() for o in OWNERS]]
    names = {r["nameWithOwner"].lower() for r in mine}
    out = []
    for r in mine:
        up = r.get("parent") or {}
        parent = "%s/%s" % ((up.get("owner") or {}).get("login", ""), up.get("name", ""))
        if r["isFork"] and parent.lower() in names:
            continue
        out.append(r)
    return out


def discover(store):
    since = ago(days=60)
    repos = []
    for o in OWNERS:
        repos += json.loads(gh("repo", "list", o, "--limit", "300", "--json",
                               "nameWithOwner,name,isFork,isArchived,isPrivate,pushedAt,parent,defaultBranchRef,homepageUrl,description"))
    commits, last = {}, {}
    for r in repos:
        if r["pushedAt"] >= since:
            found = json.loads(gh("api", "repos/%s/commits?author=%s&since=%sZ&per_page=100" % (r["nameWithOwner"], ME, since)))
            commits[r["nameWithOwner"]] = len(found)
            last[r["nameWithOwner"]] = found[0]["commit"]["author"]["date"] if found else ""
    for r in choose(repos, commits):
        full, s = r["nameWithOwner"], slug(r["name"])
        old = store.one("SELECT * FROM projects WHERE lower(repo)=lower(?)", full)
        facts = dict(commits=commits[full], active=last[full], private=int(r["isPrivate"]), branch=(r["defaultBranchRef"] or {}).get("name") or "main")
        if old:
            if r["isPrivate"] and not old["private"]:
                facts["send_ok"] = 0  # it became private since: ask again
            store.set_project(old["slug"], **facts)
            continue
        if store.project(s):
            s = slug(full)
        store.write("INSERT INTO projects(slug,name,repo,first_seen,site,about,send_ok) VALUES(?,?,?,?,?,?,?)", s, r["name"], full, now().isoformat(),
                    r["homepageUrl"] or "", r["description"] or "", 0 if r["isPrivate"] else 1)
        store.set_project(s, **facts)


def git(*args, cwd, timeout=300):
    env = dict(os.environ, PATH=PATH, GIT_TERMINAL_PROMPT="0", GIT_LFS_SKIP_SMUDGE="1", GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
    cmd = ["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "user.name=CoFounder", "-c", "user.email=cofounder@localhost",
           "-c", "commit.gpgsign=false", "-c", "credential.helper=!gh auth git-credential"]
    code, out = sh(cmd + list(args), cwd, timeout, env)
    if code:
        raise RuntimeError("git %s: %s" % (args[0], out[-400:]))
    return out


def folder(p, *more):
    return path("projects", p["slug"], *more)


def update(p):
    """The app's own copy of the main branch. It cannot push: the push address leads nowhere."""
    repo = folder(p, "repo")
    if not os.path.isdir(os.path.join(repo, ".git")):
        os.makedirs(folder(p), exist_ok=True)
        git("clone", "-q", "https://github.com/%s.git" % p["repo"], repo, cwd=folder(p), timeout=900)
    git("remote", "set-url", "--push", "origin", "cofounder-does-not-push", cwd=repo)
    git("fetch", "-q", "--prune", "origin", cwd=repo, timeout=600)
    clean(p)
    problems = checks.fetch_dependencies(repo, folder(p, "venv"))
    clean(p)
    return problems


def clean(p):
    repo, head = folder(p, "repo"), "origin/" + p["branch"]
    git("checkout", "-q", "--force", "--detach", head, cwd=repo)
    git("reset", "-q", "--hard", head, cwd=repo)
    git("clean", "-fdq", "-e", "node_modules", cwd=repo)


def tracked(tree):
    return [f for f in git("ls-files", "-z", "--cached", "--others", "--exclude-standard", cwd=tree).split("\0") if f]
