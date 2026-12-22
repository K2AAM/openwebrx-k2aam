"""K2AAM Fleet: one page to see all receivers and update them, for the phone and the computer.

Listens on this machine only. `tailscale serve` puts it on the tailnet with HTTPS and says who is
asking (Tailscale-User-Login, which callers cannot forge). Only logins in the config may use it.
"""
import base64
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from history import History        # noqa: E402
from terminals import Terminals    # noqa: E402

CONFIG = os.environ.get("K2AAM_FLEET_CONFIG", "/etc/k2aam-fleet/config.json")
HOME = os.environ.get("K2AAM_FLEET_HOME", "/var/lib/k2aam-fleet")
WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
AGENT = "/usr/local/bin/k2aam-fleet-agent"
REPO = "K2AAM/openwebrx-k2aam"
PORT = int(os.environ.get("K2AAM_FLEET_PORT", "8099"))
UPDATE_LIMIT = 85 * 60
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/graphs.js": ("graphs.js", "text/javascript; charset=utf-8"),
    "/logs.js": ("logs.js", "text/javascript; charset=utf-8"),
    "/term.js": ("term.js", "text/javascript; charset=utf-8"),
    "/vendor/xterm.js": ("vendor/xterm.js", "text/javascript; charset=utf-8"),
    "/vendor/addon-fit.js": ("vendor/addon-fit.js", "text/javascript; charset=utf-8"),
    "/vendor/xterm.css": ("vendor/xterm.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/icon-180.png": ("icon-180.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
}


def config():
    with open(CONFIG) as f:
        return json.load(f)


def from_root(client):
    """Is the other end of this local connection a program run by root? Tailscale is; the public web
    server on this machine is not, so it cannot pretend to be you by sending the login header itself."""
    want = "%s:%04X" % ("".join("%02X" % int(n) for n in reversed(client[0].split("."))), client[1])
    try:
        with open("/proc/net/tcp") as f:
            for line in f:
                part = line.split()
                if part[1] == want and part[2].endswith(":%04X" % PORT):
                    return part[7] == "0"
    except (OSError, IndexError):
        pass
    return False


def ask(receiver, word, timeout=25, **more):
    """Ask one receiver's agent. Returns (answer, None) or (None, why not)."""
    if more:
        word += " " + base64.urlsafe_b64encode(json.dumps(more).encode()).decode()
    if receiver["host"] == "local":
        command = [AGENT, *word.split()]
    else:
        command = ["ssh", "-i", HOME + "/.ssh/id_ed25519", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
                   "-o", "StrictHostKeyChecking=yes", "-o", "UserKnownHostsFile=" + HOME + "/.ssh/known_hosts",
                   "k2aam-fleet@" + receiver["host"], AGENT + " " + word]
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        if done.returncode == 0:
            return json.loads(done.stdout), None
        return None, (done.stderr.strip().splitlines() or ["no answer"])[-1][:200]
    except subprocess.TimeoutExpired:
        return None, "no answer"
    except (OSError, ValueError) as e:
        return None, str(e)[:200]


class Fleet:
    def __init__(self):
        self.lock = threading.RLock()
        self.seen = {}      # name -> {data, error, at, since}
        self.latest = {"commit": "", "at": 0, "error": ""}
        self.changes = {}   # installed commit -> list of messages
        self.wake = threading.Event()
        self.last_view = 0
        self.rebooted = {}  # name -> when it was told to
        self.job = self.load_job()

    # An update of this machine may restart this program, so the queue lives in a file.
    def load_job(self):
        try:
            with open(HOME + "/job.json") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def save_job(self):
        with open(HOME + "/job.new", "w") as f:
            json.dump(self.job, f)
        os.replace(HOME + "/job.new", HOME + "/job.json")

    def look(self, receiver):
        data, error = ask(receiver, "status")
        if data:
            busy = HISTORY.add(receiver["name"], data)
            if busy is None:
                busy = ((self.seen.get(receiver["name"]) or {}).get("data") or {}).get("load", data["load"])
            data["load"] = round(busy)
        with self.lock:
            old = self.seen.get(receiver["name"], {})
            changed = (old.get("data") is None) != (data is None) or not old
            self.seen[receiver["name"]] = {
                "data": data, "error": error, "at": time.time(),
                "since": time.time() if changed else old["since"],
            }
        return data

    def look_all(self):
        receivers = config()["receivers"]
        if receivers:
            with ThreadPoolExecutor(8) as pool:
                list(pool.map(self.look, receivers))

    def check_github(self):
        if time.time() - self.latest["at"] >= 300:
            self.ask_github()
        for one in list(self.seen.values()):
            have = (one["data"] or {}).get("commit", "")
            if re.fullmatch(r"[0-9a-f]{40}", have) and self.latest["commit"] and have != self.latest["commit"] \
                    and have not in self.changes:
                self.changes[have] = self.compare(have)

    def ask_github(self):
        try:
            done = subprocess.run(["git", "ls-remote", "https://github.com/%s.git" % REPO, "refs/heads/master"],
                                  capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL, cwd="/")
            commit = done.stdout.split()[0] if done.returncode == 0 and done.stdout else ""
        except subprocess.TimeoutExpired:
            commit = ""
        if commit and commit != self.latest["commit"]:
            self.changes = {}
        self.latest = {"commit": commit or self.latest["commit"], "at": time.time(),
                       "error": "" if commit else "GitHub does not answer"}

    def compare(self, have):
        url = "https://api.github.com/repos/%s/compare/%s...%s" % (REPO, have, self.latest["commit"])
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "k2aam-fleet"})
            with urllib.request.urlopen(request, timeout=20) as reply:
                commits = json.load(reply)["commits"]
            return [c["commit"]["message"].splitlines()[0] for c in reversed(commits) if len(c["parents"]) < 2][:12]
        except Exception:
            return []

    def poll_forever(self):
        while True:
            try:
                self.look_all()
                self.check_github()
            except Exception as e:
                print("poll:", e, file=sys.stderr)
            # look often while somebody watches, seldom otherwise
            self.wake.wait(10 if time.time() - self.last_view < 30 else 60)
            self.wake.clear()

    def start_update(self, names, who, kind="update"):
        with self.lock:
            if self.job and self.job["running"]:
                return "An update is already running."
            known = [r["name"] for r in config()["receivers"]]
            names = [n for n in known if n in names]
            if not names:
                return "No such receiver."
            self.job = {"running": True, "kind": kind, "by": who, "at": time.time(),
                        "items": [{"name": n, "state": "waiting", "text": ""} for n in names]}
            self.save_job()
        threading.Thread(target=self.run_job, daemon=True).start()
        return None

    def run_job(self):
        job = self.job
        try:
            stop = False
            for item in job["items"]:
                if item["state"] in ("done", "failed", "skipped"):
                    stop = stop or item["state"] == "failed"
                    continue
                if stop:
                    item.update(state="skipped", text="Not started, because the one before it failed")
                    self.save_job()
                    continue
                receiver = next((r for r in config()["receivers"] if r["name"] == item["name"]), None)
                if receiver is None:
                    item.update(state="skipped", text="Removed")
                    continue
                self.update_one(receiver, item, job.get("kind", "update"))
                self.save_job()
                stop = item["state"] == "failed"
        except Exception as e:
            print("update:", e, file=sys.stderr)
            for item in job["items"]:
                if item["state"] in ("waiting", "updating"):
                    item.update(state="failed", text="The Fleet page had a problem: %s" % e)
        finally:
            job["running"] = False
            self.save_job()
            self.latest["at"] = 0
            self.wake.set()

    def update_one(self, receiver, item, kind):
        if item["state"] == "waiting":
            data = self.look(receiver)
            if data is None:
                item.update(state="skipped", text="Offline")
                return
            busy = data["update"]["state"] == "running"
            item.update(state="updating", text="Starting", before=None if busy else data["update"]["started"],
                        began=time.time())
            self.save_job()
            if not busy:
                answer, error = ask(receiver, kind)
                if error or not answer["ok"]:
                    item.update(state="failed", text=error or answer["error"] or "Could not start")
                    return
        while True:
            time.sleep(float(os.environ.get("K2AAM_FLEET_STEP", "4")))
            data = self.look(receiver)
            waited = time.time() - item["began"]
            if waited > UPDATE_LIMIT:
                item.update(state="failed", text="Took too long. Look at the log")
                return
            if data is None:
                item["text"] = "Waiting for it to answer again"
                continue
            now = data["update"]
            if item["before"] is not None and now["started"] == item["before"] or now["state"] == "never":
                if waited > 60:
                    item.update(state="failed", text="The update did not start")
                    return
                continue
            if now["state"] == "running":
                item["text"] = now["step"] or "Starting"
            elif now["state"] == "ok":
                item.update(state="done", text="Updated")
                return
            else:
                why = "The update was interrupted" if now["state"] == "interrupted" else "The update failed. Look at the log"
                item.update(state="failed", text=now["error"] or why)
                return

    def view(self, who):
        self.last_view, idle = time.time(), time.time() - self.last_view > 30
        if idle:
            self.wake.set()
        with self.lock:
            out = []
            for r in config()["receivers"]:
                one = self.seen.get(r["name"])
                have = ((one or {}).get("data") or {}).get("commit", "")
                out.append({"name": r["name"], "url": r.get("url", ""), "here": r["host"] == "local", "ssh": r.get("ssh", ""),
                            "rebooted": self.rebooted.get(r["name"]),
                            "checked": one is not None, **(one or {}),
                            "behind": bool(one and one["data"] and self.latest["commit"] and have != self.latest["commit"]),
                            "changes": self.changes.get(have, [])})
            return {"now": time.time(), "receivers": out, "job": self.job, "latest": self.latest,
                    "terminal": bool(linux_user(who, {})), "terminals": TERMINALS.mine(who)}


def linux_user(who, receiver):
    """Whom this person is on a receiver, or nothing if they get no terminal."""
    user = config().get("users", {}).get(who, "")
    if user == "*":     # the owner: the login this receiver was added with
        user = receiver.get("ssh", "@").rsplit("@", 1)[0] if receiver else "*"
    return user


def find(name):
    return next((r for r in config()["receivers"] if r["name"] == name), None)


class Handler(BaseHTTPRequestHandler):
    server_version = "k2aam-fleet"
    sys_version = ""

    def log_message(self, *args):
        pass

    def send(self, code, body, kind="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def who(self):
        if not from_root(self.client_address):
            self.send(403, {"error": "Open this page over Tailscale."})
            return None
        # fleet.sh on this machine, run with sudo, shows a key that only root and this program can read
        shown = self.headers.get("X-K2AAM-Token", "")
        if shown and hmac.compare_digest(shown.encode(), TOKEN.encode()):
            return "terminal"
        login = self.headers.get("Tailscale-User-Login", "").strip().lower()
        if login and login in [a.lower() for a in config()["allow"]]:
            return login
        self.send(403, {"error": "%s may not use this page. On the control machine: fleet.sh allow %s"
                                 % (login or "Somebody without a Tailscale login", login or "LOGIN")})
        return None

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in FILES:       # the page itself holds nothing private
            name, kind = FILES[path]
            with open(os.path.join(WEB, name), "rb") as f:
                return self.send(200, f.read(), kind)
        who = self.who()
        if not who:
            return
        if path == "/api/state":
            return self.send(200, FLEET.view(who))
        if path.startswith("/api/log/"):
            receiver = next((r for r in config()["receivers"] if r["name"] == path[9:]), None)
            if receiver:
                answer, error = ask(receiver, "log")
                return self.send(200, answer or {"lines": [], "error": error})
        if path.startswith("/api/details/"):
            receiver = find(path[13:])
            if receiver:
                answer, error = ask(receiver, "details")
                return self.send(200, answer or {"error": error})
        if path == "/api/history":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            hours = {"1": 1, "24": 24, "168": 168}.get(query.get("hours", ["24"])[0], 24)
            known = [r["name"] for r in config()["receivers"]]
            return self.send(200, HISTORY.read([n for n in known if n in query.get("name", known)], hours))
        if path.startswith("/api/term/"):
            terminal = TERMINALS.get(who, path[10:])
            if terminal:
                return self.stream(terminal)
        self.send(404, {"error": "not found"})

    def stream(self, terminal):
        """What the terminal says, a line of JSON at a time, for as long as the page listens."""
        try:
            position = int(urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("from", ["0"])[0])
        except ValueError:
            position = 0
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        try:
            for piece in terminal.follow(position):
                line = b"\n" if piece is None else json.dumps(
                    {"at": piece[0], "data": base64.b64encode(piece[1]).decode()}).encode() + b"\n"
                self.wfile.write(line)
                self.wfile.flush()
            self.wfile.write(b'{"end":true}\n')
        except OSError:
            pass

    def terminal(self, who, body):
        """Everything the page tells a terminal: open, type, resize, close."""
        what = self.path[10:]
        if what == "open":
            receiver = find(body.get("name"))
            user = linux_user(who, receiver) if receiver else ""
            if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", user):
                return self.send(403, {"error": "You have no terminal here. On the control machine: fleet.sh allow %s LINUXUSER" % who})
            try:
                one = TERMINALS.open(who, receiver["name"], user, receiver["host"], (body.get("cols", 80), body.get("rows", 24)))
            except (ValueError, OSError) as e:
                return self.send(409, {"error": str(e)})
            print("%s: terminal %s as %s" % (who, receiver["name"], user), flush=True)
            return self.send(200, {"id": one.id, "name": one.name, "user": one.user})
        one = TERMINALS.get(who, body.get("id"))
        if one is None:
            return self.send(404, {"error": "This terminal is closed."})
        try:
            if what == "type":
                one.write(str(body["text"]))
            elif what == "resize":
                one.resize(body["cols"], body["rows"])
            elif what == "close":
                one.close()
        except (OSError, KeyError, ValueError, TypeError):
            pass
        self.send(200, {"ok": True})

    def journal(self, body):
        wanted = [r for r in config()["receivers"] if r["name"] in body["names"]]
        after = body.get("after") if isinstance(body.get("after"), dict) else {}
        def one(receiver):
            return receiver["name"], ask(receiver, "journal", unit=body.get("unit"), text=str(body.get("text") or "")[:200],
                                         problems=bool(body.get("problems")), after=after.get(receiver["name"]), count=300)
        out = {"lines": [], "after": {}, "errors": {}}
        with ThreadPoolExecutor(8) as pool:
            for name, (answer, error) in pool.map(one, wanted) if wanted else []:
                error = error or answer.get("error")
                if error:
                    out["errors"][name] = error
                if answer:
                    out["after"][name] = answer["after"]
                    out["lines"] += [dict(line, name=name) for line in answer["lines"]]
        out["lines"].sort(key=lambda line: line["t"])
        self.send(200, out)

    def do_POST(self):
        who = self.who()
        if not who:
            return
        # Another website cannot add this header, so it cannot press the buttons for you.
        if self.headers.get("X-K2AAM-Fleet") != "1":
            return self.send(400, {"error": "bad request"})
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if size > 200000:
                return self.send(413, {"error": "too much at once"})
            body = json.loads(self.rfile.read(size))
            names = body.get("names", [])
            assert isinstance(names, list)
        except Exception:
            return self.send(400, {"error": "bad request"})
        if self.path.startswith("/api/term/"):
            return self.terminal(who, body)
        if self.path == "/api/journal":
            return self.journal(body)
        if self.path == "/api/update":
            error = FLEET.start_update(names, who)
        elif self.path == "/api/linux":
            error = FLEET.start_update(names, who, "linux")
        elif self.path == "/api/service":
            receiver = find(names[0]) if len(names) == 1 else None
            if receiver is None:
                error = "No such receiver."
            else:
                answer, error = ask(receiver, "service", 90, unit=str(body.get("unit")))
                error = error or (None if answer["ok"] else answer["error"] or "It did not restart.")
                names = names + [str(body.get("unit"))]
        elif self.path in ("/api/restart", "/api/reboot"):
            receiver = next((r for r in config()["receivers"] if [r["name"]] == names), None)
            if receiver is None:
                error = "No such receiver."
            elif FLEET.job and FLEET.job["running"]:
                error = "Wait until the update is finished."
            else:
                answer, error = ask(receiver, self.path[5:], 90)
                if self.path == "/api/reboot" and (error or answer["ok"]):
                    # the connection may break before the answer arrives; the page shows whether it comes back
                    FLEET.rebooted[receiver["name"]], error = time.time(), None
                else:
                    error = error or (None if answer["ok"] else answer["error"] or "It did not restart.")
                FLEET.wake.set()
        elif self.path == "/api/check":
            FLEET.latest["at"], error = 0, None
            FLEET.wake.set()
        else:
            return self.send(404, {"error": "not found"})
        print("%s: %s %s%s" % (who, self.path[5:], " ".join(map(str, names)), " (%s)" % error if error else ""), flush=True)
        self.send(409 if error else 200, {"error": error} if error else {"ok": True})


if __name__ == "__main__":
    TOKEN = secrets.token_hex(24)
    with open(os.open(HOME + "/token.new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        f.write(TOKEN)
    os.replace(HOME + "/token.new", HOME + "/token")
    HISTORY = History(HOME + "/history.db")
    TERMINALS = Terminals(HOME + "/.ssh/known_hosts")
    FLEET = Fleet()
    threading.Thread(target=FLEET.poll_forever, daemon=True).start()
    if FLEET.job and FLEET.job["running"]:
        threading.Thread(target=FLEET.run_job, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
