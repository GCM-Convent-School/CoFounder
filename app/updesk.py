"""Creates the weekly task in UpDesk. Signs in as its own app (never as Claude) and keeps the sign-in in the macOS Keychain."""
import base64
import hashlib
import http.server
import json
import os
import re
import secrets
import subprocess
import threading
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("COFOUNDER_UPDESK") or "https://updesk.theupliftco.com"
CLIENT = "cofounder-mac"
ITEM = os.environ.get("COFOUNDER_KEYCHAIN") or "cofounder-updesk"


class UpdeskError(Exception):
    pass


class SignIn(UpdeskError):
    pass


class Unsure(UpdeskError):
    """The request left, but no answer came back: the task may or may not exist."""


def keep(tokens):
    value = base64.b64encode(json.dumps(tokens).encode()).decode()
    # Through stdin, so the sign-in never shows up in a process list.
    p = subprocess.run(["/usr/bin/security", "-i"], input="add-generic-password -U -a cofounder -s %s -w %s\n" % (ITEM, value),
                       capture_output=True, text=True, timeout=30)
    if p.returncode or load() != tokens:
        raise UpdeskError("The Keychain did not keep the UpDesk sign-in.")


def load():
    p = subprocess.run(["/usr/bin/security", "find-generic-password", "-a", "cofounder", "-s", ITEM, "-w"], stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, timeout=30)
    try:
        return json.loads(base64.b64decode(p.stdout.strip())) if p.returncode == 0 else None
    except ValueError:
        return None


def token_request(**form):
    req = urllib.request.Request(BASE + "/oauth/token", urllib.parse.urlencode(dict(form, client_id=CLIENT)).encode())
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        if e.code == 400:
            raise SignIn("UpDesk sign-in has ended. Run: cofounder updesk-login")
        raise UpdeskError("UpDesk sign-in answered %d" % e.code)
    except OSError as e:
        raise UpdeskError("UpDesk could not be reached: %s" % e)


def login(open_url):
    """Opens UpDesk's own approval page and waits for the answer on this Mac."""
    verifier, state = secrets.token_urlsafe(48), secrets.token_urlsafe(24)
    got = {}

    class Back(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            u = urllib.parse.urlsplit(self.path)
            q = dict(urllib.parse.parse_qsl(u.query))
            good = u.path == "/callback" and secrets.compare_digest(q.get("state", ""), state) and q.get("iss", BASE) == BASE
            if good:
                got.update(q)
            self.send_response(200 if good else 400)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"Done. You can close this page." if good else b"This is not the answer CoFounder was waiting for.")

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Back)
    srv.timeout = 5
    back = "http://127.0.0.1:%d/callback" % srv.server_port
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    open_url(BASE + "/oauth/authorize?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": CLIENT, "redirect_uri": back, "state": state, "code_challenge": challenge,
        "code_challenge_method": "S256", "resource": BASE + "/mcp"}))
    try:
        for _ in range(60):
            srv.handle_request()
            if got:
                break
    finally:
        srv.server_close()
    if "code" not in got:
        raise SignIn("UpDesk did not approve the connection" + (": " + got["error"] if got.get("error") else " in time") + ".")
    keep(token_request(grant_type="authorization_code", code=got["code"], redirect_uri=back, code_verifier=verifier, resource=BASE + "/mcp"))


lock = threading.Lock()


def access():
    """A fresh access token. Each refresh token works once, so the new one is stored before anything else happens."""
    with lock:
        t = load()
        if not t:
            raise SignIn("UpDesk is not connected yet.")
        new = token_request(grant_type="refresh_token", refresh_token=t["refresh_token"], resource=BASE + "/mcp")
        keep({"refresh_token": new["refresh_token"]})
        return new["access_token"]


def call(tool, arguments, token=None):
    token = token or access()
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}).encode()
    req = urllib.request.Request(BASE + "/mcp", body, {"Authorization": "Bearer " + token, "Content-Type": "application/json",
                                                       "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            text = r.read().decode()
    except urllib.error.HTTPError as e:
        if e.code >= 500:
            raise Unsure("UpDesk answered %d" % e.code)
        raise UpdeskError("UpDesk answered %d: %s" % (e.code, e.read(300).decode("utf-8", "replace").strip()))
    except OSError as e:
        raise Unsure("no answer from UpDesk: %s" % e)
    m = re.search(r"^data: (.*)$", text, re.M)
    try:
        res = json.loads(m.group(1) if m else text)
    except ValueError:
        raise Unsure("UpDesk's answer could not be read")
    if res.get("error"):
        raise UpdeskError(str(res["error"].get("message"))[:300])
    r = res["result"]
    if r.get("isError"):
        raise UpdeskError(" ".join(c.get("text", "") for c in r.get("content", []))[:300])
    return r.get("structuredContent") or json.loads(r["content"][0]["text"])


def post(title, body, project):
    """Creates the task, assigned to the person who connected. Returns its address."""
    args = {"title": title, "description": body}
    if project:
        args["project"] = project
    return call("add_task", args).get("url", "")


def find(title, project):
    """True when an open task with this exact title is there."""
    args = {"query": title[:200]}
    if project:
        args["project"] = project
    return any(t["title"] == title for t in call("find_tasks", args).get("tasks", []))
