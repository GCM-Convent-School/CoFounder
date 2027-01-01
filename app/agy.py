"""Runs one Antigravity job. All of CoFounder's thinking goes through here."""
import json
import os
import re
import shutil
import subprocess
import time

from conf import APP, PATH, kill, path

# Agents get no shell and no MCP servers, and can never write files: builds are written by Claude Code.
DENY = ["command(*)", "mcp(*)", "write_file(*)"]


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


def weekly_quota():
    """Percentage of the week left, or None when unknown. Raises SignIn when only the person can fix it."""
    for wait in (3, 0):  # now and then it prints nothing; one failed read should not cost an hour
        try:
            p = subprocess.run([binary(), "usage"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        except (subprocess.TimeoutExpired, OSError):
            return None
        left = parse_usage(p.stdout)
        if left is not None:
            return left
        if needs_person(p.stdout + p.stderr):
            raise SignIn(needs_person(p.stdout + p.stderr))
        time.sleep(wait)
    return None


def parse_result(stdout):
    """agy may print hints before its JSON line, so take the last line that parses."""
    for line in reversed(stdout.strip().splitlines()):
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                continue
    return None


def run(text, model, cwd, schema, minutes=15):
    """Returns (answer, info). The answer always follows the schema."""
    cmd = [binary(), "-p", text, "--model", model, "--sandbox", "--mode", "accept-edits",
           "--settings", json.dumps({"permissions": {"deny": DENY}}),
           "--output-format", "json", "--print-timeout", "%dm" % minutes, "--json-schema", json.dumps(schema)]
    start = time.time()
    # stdin must be closed: agy waits forever on an open pipe.
    p = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         errors="replace", start_new_session=True)
    try:
        out, err = p.communicate(timeout=minutes * 60 + 60)
    except subprocess.TimeoutExpired:
        kill(p)
        raise AgyError("timed out after %d minutes" % minutes)
    res = parse_result(out)
    if res is None:
        if needs_person(out + err):
            raise SignIn(needs_person(out + err))
        raise AgyError("no result (exit %s): %s" % (p.returncode, (err or out)[-400:].strip()))
    info = {"tokens": (res.get("usage") or {}).get("total_tokens", 0), "secs": round(time.time() - start)}
    answer = res.get("structured_output")
    if res.get("status") != "SUCCESS" or not answer:
        denied = ", ".join(d.get("action", "?") for d in res.get("denied_actions") or [])
        raise AgyError("empty answer (status %s%s)" % (res.get("status"), "; blocked: " + denied if denied else ""))
    return answer, info
