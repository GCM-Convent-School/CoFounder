"""Runs Claude Code for the one job it has: writing a change the founder accepted, when Claude is the chosen builder."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time

from conf import PATH, kill

TOOLS = "Read,Edit,Write,Glob,Grep"


class ClaudeError(Exception):
    pass


class SignIn(ClaudeError):
    pass


def command(model):
    """No shell, no web, no MCP servers, no plugins or hooks, and file tools that stay inside the working folder."""
    exe = shutil.which("claude", path=PATH)
    if not exe:
        raise SignIn("Claude Code is not installed.")
    return [exe, "-p", "--restricted", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}', "--tools", TOOLS,
            "--permission-mode", "acceptEdits", "--permission-prompts", "none", "--disable-slash-commands",
            "--no-session-persistence", "--model", model, "--output-format", "stream-json", "--verbose"]


def signed_in():
    """'' when Claude Code can work by itself, otherwise what the person must do. Costs no tokens."""
    exe = shutil.which("claude", path=PATH)
    if not exe:
        return "Claude Code is not installed."
    try:
        p = subprocess.run([exe, "auth", "status"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30, env=environment())
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return "" if p.returncode == 0 else "Claude Code is signed out. Run claude auth login in Terminal."


def parse_limits(text):
    """[name, % left, when it starts again] for every limit Claude lists."""
    return [[name.strip(), max(0, 100 - int(used)), at.strip()] for name, used, at in re.findall(r"(?m)^(Current [^:\n]+): (\d+)% used(?: · resets ([^(\n]+))?", text)]


def limits():
    """The same numbers as /usage. Costs no tokens. Empty when they cannot be read."""
    exe = shutil.which("claude", path=PATH)
    if not exe:
        return []
    try:
        p = subprocess.run([exe, "-p", "/usage", "--output-format", "json", "--strict-mcp-config", "--no-session-persistence"], cwd=tempfile.gettempdir(),
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=45, env=environment())
        return parse_limits(str(json.loads(p.stdout).get("result", "")))
    except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
        return []


def environment():
    keep = ("HOME", "USER", "LOGNAME", "LANG", "TMPDIR", "CLAUDE_CODE_OAUTH_TOKEN")
    return dict({k: os.environ[k] for k in keep if k in os.environ}, PATH=PATH)


def step_text(d, cwd):
    """What Claude starts doing, in one line each."""
    words = {"Read": "Reading", "Edit": "Changing", "Write": "Writing", "Glob": "Looking for", "Grep": "Searching for"}
    for c in (d.get("message") or {}).get("content") or [] if d.get("type") == "assistant" else []:
        if isinstance(c, dict) and c.get("type") == "tool_use":
            a = c.get("input") or {}
            what = str(a.get("file_path") or a.get("pattern") or "")
            yield "%s %s" % (words.get(c.get("name"), c.get("name")), what.replace(os.path.realpath(cwd), "").replace(cwd, "").lstrip("/")[:120])


def run(text, model, cwd, minutes=25, on_step=None):
    start, res, out = time.time(), None, ""
    p = subprocess.Popen(command(model), cwd=cwd, env=environment(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, errors="replace", start_new_session=True)
    timer = threading.Timer(minutes * 60, kill, [p])
    timer.start()
    try:
        try:
            p.stdin.write(text)
            p.stdin.close()
        except BrokenPipeError:
            pass  # it stopped at once; its output says why
        for line in p.stdout:
            try:
                d = json.loads(line)
            except ValueError:
                out = (out + line)[-4000:]
                continue
            if not isinstance(d, dict):
                continue
            if d.get("type") == "result":
                res = d
            for told in step_text(d, cwd) if on_step else ():
                on_step(told)
        p.wait()
    finally:
        timer.cancel()
        if p.poll() is None:
            kill(p)
        p.stdout.close()
    if res is None:
        if time.time() - start >= minutes * 60:
            raise ClaudeError("timed out after %d minutes" % minutes)
        raise ClaudeError("no result (exit %s): %s" % (p.returncode, out[-400:].strip()))
    if res.get("is_error"):
        why = str(res.get("result", ""))[:400]
        if re.search(r"(?i)authenticat|login|log in|sign in", why):
            raise SignIn("Claude Code is signed out. Run claude auth login in Terminal.")
        raise ClaudeError(why or "failed")
    u = res.get("usage") or {}
    tokens = sum(u.get(k) or 0 for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    return str(res.get("result", "")), {"tokens": tokens, "secs": round(time.time() - start)}
