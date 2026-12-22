"""K2AAM Fleet: one page to see all receivers and update them, for the phone and the computer.

Listens on this machine only. `tailscale serve` puts it on the tailnet with HTTPS and says who is
asking (Tailscale-User-Login, which callers cannot forge). Only logins in the config may use it.
"""
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CONFIG = os.environ.get("K2AAM_FLEET_CONFIG", "/etc/k2aam-fleet/config.json")
HOME = os.environ.get("K2AAM_FLEET_HOME", "/var/lib/k2aam-fleet")
WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
AGENT = "/usr/local/bin/k2aam-fleet-agent"
REPO = "K2AAM/openwebrx-k2aam"
PORT = int(os.environ.get("K2AAM_FLEET_PORT", "8099"))
UPDATE_LIMIT = 85 * 60
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/icon-180.png": ("icon-180.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
}


def config():
    with open(CONFIG) as f:
        return json.load(f)


def ask(receiver, word, timeout=25):
    """Ask one receiver's agent. Returns (answer, None) or (None, why not)."""
    if receiver["host"] == "local":
        command = [AGENT, word]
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

    def view(self):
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
            return {"now": time.time(), "receivers": out, "job": self.job, "latest": self.latest}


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
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def who(self):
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
        if not self.who():
            return
        if path == "/api/state":
            return self.send(200, FLEET.view())
        if path.startswith("/api/log/"):
            receiver = next((r for r in config()["receivers"] if r["name"] == path[9:]), None)
            if receiver:
                answer, error = ask(receiver, "log")
                return self.send(200, answer or {"lines": [], "error": error})
        self.send(404, {"error": "not found"})

    def do_POST(self):
        who = self.who()
        if not who:
            return
        # Another website cannot add this header, so it cannot press the buttons for you.
        if self.headers.get("X-K2AAM-Fleet") != "1":
            return self.send(400, {"error": "bad request"})
        try:
            size = int(self.headers.get("Content-Length") or 0)
            names = json.loads(self.rfile.read(min(size, 10000)))["names"]
            assert isinstance(names, list)
        except Exception:
            return self.send(400, {"error": "bad request"})
        if self.path == "/api/update":
            error = FLEET.start_update(names, who)
        elif self.path == "/api/linux":
            error = FLEET.start_update(names, who, "linux")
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
    FLEET = Fleet()
    threading.Thread(target=FLEET.poll_forever, daemon=True).start()
    if FLEET.job and FLEET.job["running"]:
        threading.Thread(target=FLEET.run_job, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
