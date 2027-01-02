"""Runs one Antigravity job. All of CoFounder's thinking goes through here."""
import datetime
import json
import os
import re
import shutil
import subprocess
import threading
import time

from conf import APP, PATH, kill, path

# Agents get no shell and no MCP servers. Only a build may write, and only inside its own copy of the project.
DENY = ["command(*)", "mcp(*)"]


class AgyError(Exception):
    pass


class SignIn(AgyError):
    """Only the person can fix this one, so it must not count as a failed job."""


def binary():
    for p in (shutil.which("agy", path=PATH), os.path.expanduser("~/.local/bin/agy")):
        if p and os.path.exists(p):
            return p
    raise SignIn("Antigravity (agy) is not installed.")


def template(name):
    with open(os.path.join(APP, "prompts", name + ".md"), encoding="utf-8") as f:
        return f.read()


def prompt(agent, **values):
    # One pass over the template, so text inside a value is never treated as a placeholder.
    return re.sub(r"\{\{(\w+)\}\}", lambda m: str(values[m.group(1)]) if m.group(1) in values else m.group(0), template(agent))


def needs_person(text):
    if re.search(r"(?i)verify your account|not eligible", text):
        return "Google asks you to verify your account before Antigravity works again. Run agy in Terminal and follow the link it shows."
    if re.search(r"(?i)not (signed|logged) in|please (sign|log) ?in|agy login|unauthenticated|login (has )?expired", text):
        return "Antigravity is signed out. Run agy login in Terminal."
    return ""


def parse_usage(text):
    """Lowest weekly percentage left across model groups, or None if it cannot be read."""
    found = [int(m) for m in re.findall(r"Weekly Limit Remaining\s+(\d+)%", text)]
    return min(found) if found else None


def parse_limits(text):
    """[name, % left, when it starts again] for every limit it lists."""
    out = []
    for name, left, at in re.findall(r"(?m)^(.+?) Limit Remaining\s+(\d+)%[ \t]*(\S*)", text):
        try:
            at = datetime.datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc).astimezone().strftime("%-d %b, %H:%M")
        except ValueError:
            at = ""
        out.append([" ".join(name.split()), int(left), at])
    return out


def models():
    """[name, label] for every model Antigravity offers. Empty when the list cannot be read."""
    try:
        p = subprocess.run([binary(), "models"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    except (AgyError, subprocess.TimeoutExpired, OSError):
        return []
    return [list(m) for m in re.findall(r"(?m)^([a-z0-9][\w.\-]*)\t(.+?)\s*$", p.stdout)]


limits = []  # every limit in the last reading, for the Settings page


def weekly_quota():
    """Percentage of the week left, or None when unknown. Raises SignIn when only the person can fix it."""
    for wait in (3, 0):  # now and then it prints nothing; one failed read should not cost an hour
        try:
            p = subprocess.run([binary(), "usage"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        except (subprocess.TimeoutExpired, OSError):
            return None
        left = parse_usage(p.stdout)
        if left is not None:
            limits[:] = parse_limits(p.stdout)
            return left
        if needs_person(p.stdout + p.stderr):
            raise SignIn(needs_person(p.stdout + p.stderr))
        time.sleep(wait)
    return None


def settings(folder=""):
    """folder: the only place this job may write. Without it, nothing can be written."""
    if folder:
        return json.dumps({"permissions": {"allow": ["write_file(%s)" % os.path.realpath(folder)], "deny": DENY}})
    return json.dumps({"permissions": {"deny": DENY + ["write_file(*)"]}})


def chat_command(model):
    """A session that stays open and takes one message per line. Same limits as every other agent."""
    return [binary(), "-p", "", "--input-format", "stream-json", "--output-format", "stream-json", "--model", model, "--sandbox",
            "--mode", "accept-edits", "--settings", settings()]


def step_text(u, cwd):
    """One line about a tool the agent starts using, or ''."""
    if u.get("step_type") != "tool" or u.get("state") != "ACTIVE":
        return ""
    info = u.get("tool_info") or {}
    name, args = info.get("name") or u.get("tool_name") or "", {k.lower(): v for k, v in (info.get("parameters") or {}).items() if isinstance(v, (str, int))}
    where = str(args.get("path") or args.get("absolutepath") or args.get("directorypath") or args.get("searchpath") or args.get("searchdirectory") or args.get("targetfile") or args.get("filepath") or args.get("file_path") or "")
    where = where.replace(os.path.realpath(cwd), "").replace(cwd, "").strip("/") or "the project"
    what = str(args.get("query") or args.get("pattern") or "")[:80]
    if name == "read_file":
        return "Reading %s%s" % (where, ", lines %s to %s" % (args["startline"], args["endline"]) if "startline" in args and "endline" in args else "")
    if name == "search_web":
        return "Searching the web for “%s”" % what
    if name in ("grep_search", "find_by_name"):
        return "Searching %s for “%s”" % (where, what)
    if name == "list_dir":
        return "Looking through %s" % where
    if "edit" in name or "write" in name or "replace" in name:
        return "Changing %s" % where
    return name.replace("_", " ").capitalize()


def run(text, model, cwd, schema, minutes=15, on_step=None, write=False):
    """Returns (answer, info). The answer always follows the schema. on_step is told what the agent is doing."""
    cmd = [binary(), "-p", text, "--model", model, "--sandbox", "--mode", "accept-edits",
           "--settings", settings(cwd if write else ""),
           "--output-format", "stream-json", "--print-timeout", "%dm" % minutes, "--json-schema", json.dumps(schema)]
    start = time.time()
    # stdin must be closed: agy waits forever on an open pipe.
    out, res, limit = "", None, minutes * 60 + 60
    p = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         errors="replace", start_new_session=True)
    timer = threading.Timer(limit, kill, [p])
    timer.start()
    try:
        for line in p.stdout:
            try:
                d = json.loads(line)
            except ValueError:
                out = (out + line)[-4000:]
                continue
            if not isinstance(d, dict):
                continue
            if d.get("event") == "result":
                res = d.get("result")
            elif on_step and step_text(d.get("step_update") or {}, cwd):
                on_step(step_text(d["step_update"], cwd))
        p.wait()
    finally:
        timer.cancel()
        if p.poll() is None:
            kill(p)
        p.stdout.close()
    if res is None and time.time() - start >= limit:
        raise AgyError("timed out after %d minutes" % minutes)
    if res is None:
        if needs_person(out):
            raise SignIn(needs_person(out))
        raise AgyError("no result (exit %s): %s" % (p.returncode, out[-400:].strip()))
    info = {"tokens": (res.get("usage") or {}).get("total_tokens", 0), "secs": round(time.time() - start)}
    answer = res.get("structured_output")
    if res.get("status") != "SUCCESS" or not answer:
        denied = ", ".join(d.get("action", "?") for d in res.get("denied_actions") or [])
        raise AgyError("empty answer (status %s%s%s)" % (res.get("status"), ": " + str(res["error"])[:300] if res.get("error") else "", "; blocked: " + denied if denied else ""))
    return answer, info
