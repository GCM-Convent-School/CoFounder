"""Runs Claude Code for the one job it has: writing a change the founder accepted."""
import json
import os
import re
import shutil
import subprocess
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
            "--no-session-persistence", "--model", model, "--output-format", "json"]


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


def environment():
    keep = ("HOME", "USER", "LOGNAME", "LANG", "TMPDIR", "CLAUDE_CODE_OAUTH_TOKEN")
    return dict({k: os.environ[k] for k in keep if k in os.environ}, PATH=PATH)


def run(text, model, cwd, minutes=25):
    start = time.time()
    p = subprocess.Popen(command(model), cwd=cwd, env=environment(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, errors="replace", start_new_session=True)
    try:
        out, err = p.communicate(text, timeout=minutes * 60)
    except subprocess.TimeoutExpired:
        kill(p)
        raise ClaudeError("timed out after %d minutes" % minutes)
    try:
        res = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise ClaudeError("no result (exit %s): %s" % (p.returncode, (err or out)[-400:].strip()))
    if res.get("is_error"):
        why = str(res.get("result", ""))[:400]
        if re.search(r"(?i)authenticat|login|log in|sign in", why):
            raise SignIn("Claude Code is signed out. Run claude auth login in Terminal.")
        raise ClaudeError(why or "failed")
    u = res.get("usage") or {}
    tokens = sum(u.get(k) or 0 for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    return str(res.get("result", "")), {"tokens": tokens, "secs": round(time.time() - start)}
