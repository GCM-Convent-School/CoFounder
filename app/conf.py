"""Where things live, the settings the dashboard can change, and small helpers used everywhere."""
import datetime
import json
import os
import re
import signal
import subprocess
import threading

APP = os.path.dirname(os.path.abspath(__file__))
HOME = os.environ.get("COFOUNDER_HOME") or os.path.expanduser("~/.cofounder")
PORT = int(os.environ.get("COFOUNDER_PORT") or 4780)
PATH = ":".join([os.path.expanduser("~/.local/bin"), "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"])

# name: (default, kind, lowest, highest, label). The Settings page is drawn from this table.
SETTINGS = {
    "idle_minutes": (10, "int", 1, 240, "Idle minutes before it may start"),
    "projects_per_day": (1, "int", 1, 5, "Projects reviewed per day"),
    "report_day": ("Monday", "day", None, None, "Day of the weekly report"),
    "ideas_per_project": (3, "int", 1, 3, "Most ideas per project each week"),
    "agy_min_quota": (40, "int", 0, 95, "Stop Antigravity below this % of its weekly quota (0 = never stop)"),
    "claude_min_quota": (20, "int", 0, 95, "Stop Claude builds below this % of its weekly quota (0 = never stop)"),
    "builder": ("Antigravity", "builder", None, None, "Who builds, unless you choose otherwise for an idea"),
    "builds_per_day": (3, "int", 0, 10, "Builds per day, by both together"),
    "model_scan": ("gemini-4-hydrogen-high", "model", None, None, "Model that finds ideas"),
    "model_critic": ("gemini-helium-high", "model", None, None, "Model that challenges ideas (must differ)"),
    "model_brain": ("gemini-helium-medium", "model", None, None, "Model that studies a project"),
    "model_retro": ("gemini-helium-medium", "model", None, None, "Model that writes lessons"),
    "model_review": ("gemini-helium-high", "model", None, None, "Model that reviews builds"),
    "model_explain": ("gemini-helium-medium", "model", None, None, "Model that puts ideas in plain words"),
    "model_talk": ("gemini-helium-low", "either", None, None, "Partner: talks an idea through with you"),
    "model_desk": ("gemini-helium-low", "either", None, None, "Chief of staff: answers on the home page"),
    "model_build_agy": ("gemini-4-hydrogen-high", "model", None, None, "Antigravity model that builds (must differ from the reviewer)"),
    "model_build": ("opus", "claude", None, None, "Claude model that builds"),
    "pending_first": ("Yes", "yesno", None, None, "Finish pending work before looking for new ideas"),
    "open_by_itself": ("Yes", "yesno", None, None, "Open the dashboard when I come back and something new is waiting (once a day at most)"),
    "updesk_project": ("", "text", None, None, "UpDesk project for the weekly report"),
}
BUILDERS = ("Antigravity", "Claude")
CLAUDE_MODELS = [["opus", "Claude Opus"], ["sonnet", "Claude Sonnet"], ["haiku", "Claude Haiku"], ["fable", "Claude Fable"]]  # always the newest of each
# Used until the real list has been read from `agy models`.
AGY_MODELS = [["gemini-%s-%s" % (k, x.lower()), "Gemini %s (%s)" % (n, x)] for k, n in (("helium", "Helium"), ("4-hydrogen", "Hydrogen")) for x in ("High", "Medium", "Low")]
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
OWNERS = ["modidiviyansh", "GCM-Convent-School"]
ME = "modidiviyansh"
MAX_CHANGED_LINES = 600
MEASURE_AFTER_DAYS = 14
EXPIRE_DAYS = 21
SCANS_PER_REVIEW = 3
MAX_WAITING = 6  # a project with this many undecided ideas is not scanned for more


def path(*p):
    return os.path.join(HOME, *p)


def now():
    return datetime.datetime.now().replace(microsecond=0)


def plain_steps(steps):
    """What an agent did, for someone who does not read code: no file names, and the same thing in a row only once."""
    out = []
    for x in steps:
        x = x if x.startswith("Searching the web") else next((v for k, v in (("Reading", "Reading the app"), ("Looking", "Looking through the app"), ("Searching", "Looking through the app"),
                                                                              ("Changing", "Making the change"), ("Writing", "Making the change"), ("Creating", "Making the change")) if x.startswith(k)), "Working on it")
        if out and out[-1][0] == x:
            out[-1][1] += 1
        else:
            out.append([x, 1])
    return [x if n == 1 else "%s, %d places" % (x, n) for x, n in out]


def moment(text):
    """'2 Jan, 14:12' and 'Jan 2 at 5:10pm', as the engines write them -> ISO time, or ''."""
    t, here = text.strip(), now()
    for f in ("%d %b, %H:%M", "%b %d at %I:%M%p", "%b %d at %I%p", "%b %d, %I:%M%p", "%b %d, %I%p"):
        for year in (here.year, here.year + 1, here.year - 1):  # neither writes the year: take the one that is near
            try:
                d = datetime.datetime.strptime("%d %s" % (year, t), "%Y " + f)
            except ValueError:
                continue
            if abs((d - here).days) < 180:
                return d.isoformat()
    return ""


def clock(iso):
    d = datetime.datetime.fromisoformat(iso)
    return d.strftime("%H:%M" if d.date() == now().date() else "%-d %b, %H:%M")


def ago(**kw):
    return (now() - datetime.timedelta(**kw)).isoformat()


def read(p, default=""):
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return default


def save(p, text, mode=None):
    """Write then rename, so a crash never leaves half a file. Each writer has its own temporary file."""
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = "%s.%d-%d.tmp" % (p, os.getpid(), threading.get_ident())
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    if mode:
        os.chmod(tmp, mode)
    os.replace(tmp, p)


def setting(store, name):
    v = store.get("set:" + name)
    default, kind = SETTINGS[name][:2]
    return default if v == "" else int(v) if kind == "int" else v


def is_claude(model):
    return model.startswith("claude-") or model in [m for m, _ in CLAUDE_MODELS]


def check_setting(name, value):
    """The cleaned value, or ValueError with a sentence for the person."""
    default, kind, low, high, label = SETTINGS[name]
    value = str(value).strip()
    if kind == "int":
        if not re.match(r"^\d{1,4}$", value) or not low <= int(value) <= high:
            raise ValueError("%s: use a number from %d to %d." % (label, low, high))
        return int(value)
    if kind == "day" and value not in DAYS:
        raise ValueError("%s: choose a weekday." % label)
    if kind == "yesno" and value not in ("Yes", "No"):
        raise ValueError("%s: choose Yes or No." % label)
    if kind == "builder" and value not in BUILDERS:
        raise ValueError("%s: choose Antigravity or Claude." % label)
    if kind in ("model", "claude", "either") and not re.match(r"^[A-Za-z0-9][A-Za-z0-9._\-]{0,80}$", value):
        raise ValueError("%s: use the model's name, without spaces." % label)
    if kind == "model" and is_claude(value) or kind == "claude" and not is_claude(value):
        raise ValueError("%s: choose %s model." % (label, "a Claude" if kind == "claude" else "an Antigravity"))
    if kind == "text" and (len(value) > 100 or "\n" in value):
        raise ValueError("%s: too long." % label)
    return value


def sh(cmd, cwd=None, timeout=300, env=None, stdin=None):
    """Runs a command and returns (exit code, output). On timeout everything it started is stopped too."""
    p = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", start_new_session=True)
    try:
        out, _ = p.communicate(stdin, timeout=timeout)
        return p.returncode, (out or "").strip()
    except subprocess.TimeoutExpired:
        kill(p)
        return 124, "timed out after %d seconds" % timeout


def kill(p):
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except OSError:
        pass
    try:
        p.communicate(timeout=5)
    except (subprocess.TimeoutExpired, ValueError):
        pass


def plain_markdown(text):
    """Models sometimes wrap a markdown answer in a code fence or in another JSON object."""
    text = text.strip()
    m = re.match(r"^```\w*\n(.*)\n```$", text, re.S)
    if m:
        text = m.group(1).strip()
    if text.startswith("{"):
        try:
            inner = [v for v in json.loads(text).values() if isinstance(v, str)]
            return inner[0].strip() if inner else text
        except (ValueError, AttributeError):
            pass
    return text
