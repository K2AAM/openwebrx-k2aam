"""K2AAM Fleet: one page to see all receivers and update them, for the phone and the computer.

Listens on this machine only. `tailscale serve` puts it on the tailnet with HTTPS and says who is
asking (Tailscale-User-Login, which callers cannot forge). Only logins in the config may use it.
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import shlex
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from backups import Backups        # noqa: E402
from beacons import MORNING, Beacons    # noqa: E402
from decodes import Decodes, where    # noqa: E402
from fax_archive import FaxArchive
from history import History
from receiver_lab import ReceiverLab, pair        # noqa: E402
from mirror import HELPERS, Mirror     # noqa: E402
from push import Push              # noqa: E402
from terminals import Terminals    # noqa: E402
from watch import Watch            # noqa: E402

CONFIG = os.environ.get("K2AAM_FLEET_CONFIG", "/etc/k2aam-fleet/config.json")
HOME = os.environ.get("K2AAM_FLEET_HOME", "/var/lib/k2aam-fleet")
WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
AGENT = "/usr/local/bin/k2aam-fleet-agent"
KIT = "/usr/local/lib/k2aam-fleet/kit/fleet/fleet.sh"
REPO = "K2AAM/openwebrx-k2aam"
PORT = int(os.environ.get("K2AAM_FLEET_PORT", "8099"))
UPDATE_LIMIT = 85 * 60
# After an update the receiver is watched before the next one gets it, and before the last one counts as done
WATCH_NEXT, WATCH_LAST = [int(n) for n in os.environ.get("K2AAM_FLEET_WATCH", "600,180").split(",")]
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
    "/lab.js": ("lab.js", "text/javascript; charset=utf-8"),
    "/radio.js": ("radio.js", "text/javascript; charset=utf-8"),
    "/care.js": ("care.js", "text/javascript; charset=utf-8"),
    "/graphs.js": ("graphs.js", "text/javascript; charset=utf-8"),
    "/logs.js": ("logs.js", "text/javascript; charset=utf-8"),
    "/term.js": ("term.js", "text/javascript; charset=utf-8"),
    "/vendor/xterm.js": ("vendor/xterm.js", "text/javascript; charset=utf-8"),
    "/vendor/addon-fit.js": ("vendor/addon-fit.js", "text/javascript; charset=utf-8"),
    "/vendor/xterm.css": ("vendor/xterm.css", "text/css; charset=utf-8"),
    "/fax-analysis.js": ("fax-analysis.js", "text/javascript; charset=utf-8"),
    "/fax.js": ("fax.js", "text/javascript; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/icon-180.png": ("icon-180.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
}


def config():
    with open(CONFIG) as f:
        return json.load(f)


def change_config(change):
    """change(conf) edits the list of receivers and people; it raises ValueError to refuse."""
    with CHANGING:
        conf = config()
        change(conf)
        with open(CONFIG + ".new", "w") as f:
            json.dump(conf, f, indent=2)
        os.replace(CONFIG + ".new", CONFIG)


def settings():
    """What can be set on the Settings page, apart from receivers and people."""
    out = {"hot": 90, "heal": {}, "beacons": {}, "paused": False, **{k: True for k in AUTO}}
    try:
        with open(HOME + "/settings.json") as f:
            out.update(json.load(f))
    except (OSError, ValueError):
        pass
    return out


def active_settings():
    """The same, with everything automatic off while Fleet is paused."""
    out = settings()
    if out["paused"]:
        out.update({k: False for k in AUTO})
    return out


def change_settings(**new):
    with CHANGING:
        now = settings()
        now.update(new)
        with open(HOME + "/settings.new", "w") as f:
            json.dump(now, f)
        os.replace(HOME + "/settings.new", HOME + "/settings.json")


CHANGING = threading.RLock()
# What Fleet does by itself; each can be switched off, and "paused" stops them all
AUTO = ("alerts", "guard", "repairs", "watching", "backups", "copies", "beaconing", "summary", "faxsync")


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


def command_for(receiver, word, **more):
    """How to run one of the agent's words on a receiver."""
    if more:
        word += " " + base64.urlsafe_b64encode(json.dumps(more).encode()).decode()
    if receiver["host"] == "local":
        return [AGENT, *word.split()]
    return ["ssh", "-i", HOME + "/.ssh/id_ed25519", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
                   "-o", "StrictHostKeyChecking=yes", "-o", "UserKnownHostsFile=" + HOME + "/.ssh/known_hosts",
                   "k2aam-fleet@" + receiver["host"], AGENT + " " + word]


def ask(receiver, word, timeout=25, stdin=None, **more):
    """Ask one receiver's agent. Returns (answer, None) or (None, why not)."""
    command = command_for(receiver, word, **more)
    try:
        done = subprocess.run(command, capture_output=True, timeout=timeout,
                              **({"input": stdin} if stdin is not None else {"stdin": subprocess.DEVNULL}))
        if done.returncode == 0:
            return json.loads(done.stdout), None
        return None, (done.stderr.decode(errors="replace").strip().splitlines() or ["no answer"])[-1][:200]
    except subprocess.TimeoutExpired:
        return None, "no answer"
    except (OSError, ValueError) as e:
        return None, str(e)[:200]


def fetch_backup(receiver):
    done = subprocess.run(command_for(receiver, "backup"), capture_output=True, timeout=120, stdin=subprocess.DEVNULL)
    if done.returncode:
        why = (done.stderr.decode(errors="replace").strip().splitlines() or ["no answer"])[-1]
        raise RuntimeError("update this receiver once, then it can be backed up" if "unknown request" in why else why)
    return done.stdout


def fetch_copy(receiver, name, file):
    done = subprocess.run(command_for(receiver, "give", name=name, file=file), capture_output=True, timeout=120, stdin=subprocess.DEVNULL)
    if done.returncode:
        raise RuntimeError("could not get a copy back")
    return done.stdout


def sick(data):
    """What an update may have broken, or nothing."""
    if data["service"] != "active" or not data["web"]:
        return "the receiver does not answer"
    if data.get("broken"):
        return "the receiver lost its radio"
    return ""


def repair(name, service):
    """For the watcher: restart something. Returns an error or None."""
    receiver = find(name)
    if receiver is None:
        return "it was removed"
    answer, error = ask(receiver, "service", 100, unit=service)
    return error or (None if answer["ok"] else answer["error"] or "it did not restart")


def tell(name, text, tag):
    if not active_settings()["alerts"]:
        return
    PUSH.send(name, text, [a.lower() for a in config()["allow"]], tag=tag)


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
        job = self.job
        WATCH.see(receiver["name"], data, bool(data and data["update"]["state"] == "running") or bool(
            job and job["running"] and any(i["name"] == receiver["name"] and i["state"] == "updating" for i in job["items"])))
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

    def chores(self):
        """Backups that are due, and listening to the brokers the receivers report to."""
        receivers, changed, auto = config()["receivers"], False, active_settings()
        for receiver in receivers:
            name = receiver["name"]
            if (self.seen.get(name) or {}).get("data") and auto["backups"] and BACKUPS.due(name) and not (self.job and self.job["running"]):
                error = BACKUPS.make(receiver)
                changed = True
                if error and BACKUPS.complain(name):
                    HISTORY.note(name, "bad", "The nightly backup does not work: " + error)
                    tell(name, "The nightly backup does not work: " + error, name + " backup")
        DECODES.follow({r["name"]: broker for r in receivers for broker in [where(BACKUPS.known_settings(r["name"]), r["host"])] if broker})
        here = next((r["name"] for r in receivers if r["host"] == "local"), "The control machine")
        helpers = [r for r in receivers if r["host"] != "local"][:HELPERS]
        for rank, helper in enumerate(helpers):
            if (self.seen.get(helper["name"]) or {}).get("data"):
                MIRROR.step(helper, rank, dict(PUSH.plan([a.lower() for a in config()["allow"]] if auto["guard"] and auto["alerts"] else []), name=here),
                            changed, auto["copies"])
        self.beacon_time(auto)

    def beacon_time(self, auto):
        now, slot = time.localtime(), BEACONS.slot()
        if auto["beaconing"] and slot and BEACONS.state["slot"] != slot and any(auto["beacons"].values()):
            BEACONS.state["slot"] = slot
            BEACONS.save()
            self.start_beacons([n for n, on in auto["beacons"].items() if on])
        today = time.strftime("%Y-%m-%d", now)
        if now.tm_hour == MORNING and BEACONS.state["told"] != today:
            BEACONS.state["told"] = today
            BEACONS.save()
            names = [n for n, on in auto["beacons"].items() if on and find(n)]
            text = BEACONS.summary(names, next((BEACONS.places[n] for n in names if BEACONS.places.get(n)), None)) if names else ""
            if text:
                HISTORY.note("Beacons", "good", text)
                if auto["summary"]:
                    tell("Beacons", text, "beacons")

    def start_beacons(self, names):
        """Listen on these receivers at the same time. Returns why not, or None."""
        receivers = [r for r in config()["receivers"] if r["name"] in names and (self.seen.get(r["name"]) or {}).get("data")]
        with self.lock:
            if BEACONS.running:
                return "Already listening. This takes a few minutes."
            if self.job and self.job["running"]:
                return "Wait until the update is finished."
            if not receivers:
                return "No such receiver is online."
            BEACONS.running = True

        def one(receiver):
            name, began = receiver["name"], time.time()
            try:
                place = BEACONS.places.get(name)
                if not place:
                    answer, _ = ask(receiver, "details")
                    place = (answer or {}).get("gps")
                    if place and any(place):
                        BEACONS.places[name] = place
                        BEACONS.save()
                    else:
                        return HISTORY.beacon_run(name, began, {"error": "Set the receiver's location in its own settings first."})
                wanted = json.dumps({"seconds": 75, "beacons": [b[:2] for b in BEACONS.near(place)]}).encode()
                answer, error = ask(receiver, "beacons", 620, stdin=wanted)
                HISTORY.beacon_run(name, began, answer or {"error": "Update this receiver once." if "unknown request" in error else error})
            except Exception as e:
                print("beacons:", name, e, file=sys.stderr, flush=True)

        def everyone():
            try:
                with ThreadPoolExecutor(8) as pool:
                    list(pool.map(one, receivers))
            finally:
                BEACONS.running = False
        threading.Thread(target=everyone, daemon=True).start()
        return None

    def chores_forever(self):
        time.sleep(float(os.environ.get("K2AAM_FLEET_FIRST", "20")))
        while True:
            try:
                self.chores()
            except Exception as e:
                print("chores:", e, file=sys.stderr, flush=True)
            time.sleep(60)

    def fax_forever(self):
        global FAXES
        time.sleep(15)
        while True:
            try:
                receivers = config()["receivers"]
                with self.lock:
                    online = {r["name"] for r in receivers if (self.seen.get(r["name"]) or {}).get("data")}
                    updating = bool(self.job and self.job["running"])
                if FAXES is None:
                    FAXES = FaxArchive(HOME, ask)
                FAXES.sync(receivers, online, active_settings()["faxsync"] and not updating)
            except Exception as error:
                print("fax archive:", error, file=sys.stderr, flush=True)
            time.sleep(120)

    def lab_forever(self):
        while True:
            time.sleep(30)
            try:
                if settings()["paused"] or (self.job and self.job["running"]) or BEACONS.running:
                    continue
                LAB.poll(config()["receivers"])
            except Exception as error:
                print("Receiver Lab skipped:", error, file=sys.stderr, flush=True)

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
                kind = job.get("kind", "update")
                self.update_one(receiver, item, kind)
                if kind == "update" and item["state"] == "done" and item.get("new") and active_settings()["watching"]:
                    self.save_job()
                    self.look_after(receiver, item, WATCH_LAST if item is job["items"][-1] else WATCH_NEXT)
                self.save_job()
                stop = item["state"] == "failed"
        except Exception as e:
            print("update:", e, file=sys.stderr)
            for item in job["items"]:
                if item["state"] in ("waiting", "updating"):
                    item.update(state="failed", text="The RadioOps page had a problem: %s" % e)
        finally:
            job["running"] = False
            self.save_job()
            what = {"linux": "Linux update", "rollback": "way back"}.get(job.get("kind"), "update")
            for item in job["items"]:
                if item["state"] == "failed":
                    HISTORY.note(item["name"], "bad", "The %s failed: %s" % (what, item["text"]))
                    tell(item["name"], "The %s failed: %s" % (what, item["text"]), item["name"] + " update")
                elif item["state"] == "done":
                    HISTORY.note(item["name"], "good", {"linux": "Installed Linux updates", "rollback": "Went back to the version before"}.get(job.get("kind"), "Updated the receiver"))
            self.latest["at"] = 0
            self.wake.set()

    def update_one(self, receiver, item, kind):
        if item.get("calm"):        # it was being watched when this program restarted
            item.update(state="done")
            return
        if item["state"] == "waiting":
            data = self.look(receiver)
            if data is None:
                item.update(state="skipped", text="Offline")
                return
            busy = data["update"]["state"] == "running"
            item.update(state="updating", text="Starting", had=data["commit"], well=not sick(data), before=None if busy else data["update"]["started"],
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
                item.update(state="done", text={"linux": "Linux is up to date", "rollback": "Went back"}.get(kind, "Updated"),
                            new=data["commit"] != item.get("had"))
                return
            else:
                why = "The update was interrupted" if now["state"] == "interrupted" else "The update failed. Look at the log"
                item.update(state="failed", text=now["error"] or why)
                return

    def look_after(self, receiver, item, seconds):
        """Watch a freshly updated receiver. If it goes bad, put the version before back."""
        item["calm"] = item.get("calm") or time.time()
        item.update(state="updating")
        bad = 0
        while time.time() - item["calm"] < seconds:
            left = seconds - (time.time() - item["calm"])
            item["text"] = "Updated. Watching it for %d more minute%s" % (left // 60 + 1, "" if left < 60 else "s")
            time.sleep(float(os.environ.get("K2AAM_FLEET_STEP", "4")))
            data = self.look(receiver)
            why = "it went offline" if data is None else sick(data)
            bad = (bad or time.time()) if why else 0
            # a machine that is offline cannot be told to go back; one that was already ill is not the update's fault
            if bad and time.time() - bad > min(90, seconds / 2) and item.get("well", True):
                if data is None or not data.get("previous"):
                    item.update(state="failed", text="Updated, but then " + why)
                    return
                item["text"] = "Going back, because " + why
                self.save_job()
                again = {"state": "waiting"}
                self.update_one(receiver, again, "rollback")
                item.update(state="failed", text="Updated, but then %s. %s" % (
                    why, "The version before is back" if again["state"] == "done" else "Going back did not work either: " + again["text"]))
                return
        item.update(state="done", text="Updated")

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
                    "terminal": bool(linux_user(who, {})), "terminals": TERMINALS.mine(who),
                    "trouble": WATCH.now(), "build": BUILD, "paused": settings()["paused"]}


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

    def send(self, code, body, kind="application/json", more=()):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        for head in more:
            self.send_header(*head)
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
        if path == "/api/operations":
            try:
                summary = FAXES.summary([r["name"] for r in config()["receivers"]], active_settings()["faxsync"]) if FAXES else {"error": "Archive unavailable"}
            except Exception as error:
                print("fax archive summary:", error, file=sys.stderr, flush=True)
                summary = {"error": "Archive unavailable"}
            return self.send(200, {"events": HISTORY.events(12), "faxes": summary})
        if path == "/api/faxes":
            if FAXES is None:
                return self.send(503, {"error": "Archive unavailable"})
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            try:
                value = lambda key: query.get(key, [None])[0]
                limit, offset = int(value("limit") or 24), int(value("offset") or 0)
                frequency = int(value("frequency_hz")) if value("frequency_hz") else None
                if not 1 <= limit <= 100 or not 0 <= offset <= 10000 or (frequency is not None and not 1 <= frequency <= 100_000_000_000):
                    raise ValueError("Invalid fax filter")
                return self.send(200, FAXES.list(name=value("receiver"), station=value("station"),
                    frequency=frequency, source=value("source"), limit=limit, offset=offset))
            except (ValueError, TypeError):
                return self.send(400, {"error": "Invalid archive filter"})
            except Exception as error:
                print("fax archive list:", error, file=sys.stderr, flush=True)
                return self.send(503, {"error": "Archive unavailable"})
        if path.startswith("/api/faxes/image/"):
            identifier = path.removeprefix("/api/faxes/image/")
            try:
                image = FAXES.image(identifier) if FAXES else None
            except Exception as error:
                print("fax archive image:", error, file=sys.stderr, flush=True)
                return self.send(503, {"error": "Archive unavailable"})
            if image is None:
                return self.send(404, {"error": "Capture not found or expired"})
            fmt, data = image
            if fmt not in ("png", "bmp"):
                return self.send(404, {"error": "Unsupported image"})
            return self.send(200, data, "image/" + fmt)
        if path == "/api/care":
            conf = config()
            return self.send(200, {
                "events": HISTORY.events(), "key": PUSH.public(), "devices": PUSH.mine(who), "settings": settings(), "me": who,
                "admin": bool(linux_user(who, {})), "allow": [{"login": a, "user": conf.get("users", {}).get(a, "")} for a in conf["allow"]],
                "receivers": conf["receivers"], "mqtt": DECODES.about(), "helpers": MIRROR.about(),
                "backups": {r["name"]: {**{k: BACKUPS.about(r["name"])[k] for k in ("ok", "error")}, "files": BACKUPS.files(r["name"])}
                            for r in conf["receivers"]}})
        if path.startswith("/api/backup/"):
            part = path.split("/")
            if len(part) == 5 and find(part[3]) and self.admin(who):
                try:
                    data = BACKUPS.read(part[3], part[4])
                except (OSError, ValueError):
                    return self.send(404, {"error": "There is no such backup."})
                print("%s: downloaded backup %s of %s" % (who, part[4], part[3]), flush=True)
                return self.send(200, data, "application/gzip", [("Content-Disposition", 'attachment; filename="%s-%s"' % (part[3], part[4]))])
            return
        if path == "/api/beacons":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            when, names = query.get("when", ["night"])[0], [r["name"] for r in config()["receivers"]]
            since, until = BEACONS.night() if when == "night" else (time.time() - 7 * 86400 if when == "week" else 0, None)
            heard, runs = HISTORY.beacons(names, since, until)
            place = next((BEACONS.places[n] for n in names if BEACONS.places.get(n)), None)
            for b in heard:
                b.update(BEACONS.who(b["khz"], b["ident"], place))
            return self.send(200, {"heard": heard, "runs": runs, "since": since, "on": settings()["beacons"], "running": BEACONS.running,
                                   "allowed": active_settings()["beaconing"], "now": time.time()})
        if path in ("/api/noise", "/api/listening", "/api/spots", "/api/spottable"):
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            receivers = [r for r in config()["receivers"] if r["name"] in query.get("name", [r["name"]])]
            names = [r["name"] for r in receivers]
            try:
                hours = max(1, min(24 * 31, int(query.get("hours", ["24"])[0])))
                after = int(query.get("after", ["0"])[0])
            except ValueError:
                return self.send(400, {"error": "bad request"})
            if path == "/api/listening":
                return self.send(200, HISTORY.listening(names, hours))
            if path == "/api/spots":
                return self.send(200, {"spots": HISTORY.spots(names, after, query.get("text", [""])[0][:60]), "mqtt": DECODES.about()})
            if path == "/api/spottable":
                return self.send(200, HISTORY.spot_table(names, min(hours, 168)))
            with ThreadPoolExecutor(8) as pool:
                found = list(pool.map(lambda r: ask(r, "noise", hours=hours), receivers))
            return self.send(200, {"hours": hours, "now": time.time(),
                                   "names": {n: a or {"error": e} for n, (a, e) in zip(names, found)}})
        if path.startswith("/api/term/"):
            terminal = TERMINALS.get(who, path[10:])
            if terminal:
                return self.stream(terminal)
        self.send(404, {"error": "not found"})

    def admin(self, who):
        """People with terminals may change settings and touch backups; the others only look and press the update buttons."""
        if linux_user(who, {}) or who == "terminal":
            return True
        self.send(403, {"error": "Only people with terminals may do this."})
        return False

    def manage(self, who, body):
        """The Settings page. Returns an error or None."""
        what = self.path[12:]
        login, name = str(body.get("login", "")).strip().lower(), str(body.get("name", ""))
        def change(conf):
            one = next((r for r in conf["receivers"] if r["name"] == name), None)
            if what in ("receiver", "remove", "move") and one is None:
                raise ValueError("There is no receiver called %s." % name)
            if what == "receiver":
                url = str(body.get("url", "")).strip()
                if url and not re.fullmatch(r"https?://[^\s\"'<>]{3,200}", url):
                    raise ValueError("The address must start with http:// or https://")
                one["url"] = url
            elif what == "remove":
                if one["host"] == "local":
                    raise ValueError("This is the control machine. On it, run: fleet.sh uninstall")
                conf["receivers"].remove(one)
            elif what == "move":
                at = conf["receivers"].index(one)
                conf["receivers"].insert(max(0, at - 1), conf["receivers"].pop(at))
            elif what == "allow":
                user = str(body.get("user", "")).strip()
                if not re.fullmatch(r"[^\s@\"'<>]{1,64}@[a-z0-9.-]{2,80}", login):
                    raise ValueError("Give the login they use for Tailscale, like name@example.com")
                if user and (user == "root" or not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", user)):
                    raise ValueError("That is not a normal Linux user name.")
                if conf.get("users", {}).get(login) == "*":
                    raise ValueError("That is the owner. Nothing to change.")
                if login not in [a.lower() for a in conf["allow"]]:
                    conf["allow"].append(login)
                users = conf.setdefault("users", {})
                users.pop(login, None)
                if user:
                    users[login] = user
            elif what == "deny":
                if login == who or conf.get("users", {}).get(login) == "*":
                    raise ValueError("You cannot remove yourself or the owner.")
                conf["allow"] = [a for a in conf["allow"] if a.lower() != login]
                conf.get("users", {}).pop(login, None)
        gone = find(name) if what == "remove" else None
        try:
            if what == "hot":
                degrees = int(body["hot"])
                if not 60 <= degrees <= 105:
                    raise ValueError("Choose between 60 and 105 °C.")
                change_settings(hot=degrees)
            elif what in ("heal", "beacons") and find(name):
                change_settings(**{what: {**settings()[what], name: bool(body.get("on"))}})
            elif what == "auto" and body.get("key") in AUTO + ("paused",):
                change_settings(**{body["key"]: bool(body.get("on"))})
                if body["key"] == "paused":
                    HISTORY.note("RadioOps", "fix", "%s %s RadioOps" % (who, "paused" if body.get("on") else "resumed"))
            elif what in ("receiver", "remove", "move", "allow", "deny"):
                change_config(change)
                if what == "remove":
                    WATCH.forget(name)
                    MIRROR.forget(name)
                    if gone:       # it need not watch us any more
                        threading.Thread(target=ask, args=(gone, "guard"), kwargs={"stdin": b'{"name":"","wait":600,"key":"","devices":[]}'}, daemon=True).start()
            else:
                return "bad request"
        except (ValueError, KeyError, TypeError) as e:
            return str(e)
        return None

    def adding(self, who, body):
        """Adding a receiver is fleet.sh add, in a terminal: its password questions are answered there, not here."""
        name, target, url = (str(body.get(k, "")).strip() for k in ("name", "target", "url"))
        here = next((r for r in config()["receivers"] if r["host"] == "local"), None)
        user = linux_user(who, here) if here else ""
        problem = ("You have no terminal on the control machine." if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", user)
                   else "Use only letters, digits, dots and dashes in the name." if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,30}", name)
                   else "Give the receiver as user@address, with its normal user." if not re.fullmatch(r"(?!root@)[a-z_][a-z0-9_-]{0,31}@[A-Za-z0-9][A-Za-z0-9.:-]{0,100}", target)
                   else "The address must start with http:// or https://" if url and not re.fullmatch(r"https?://[^\s\"'<>]{3,200}", url)
                   else "The control machine is already on the page." if here["name"] == name else "")
        if problem:
            return self.send(409, {"error": problem})
        run = " ".join(map(shlex.quote, ["bash", KIT, "add", name, target] + ([url] if url else [])))
        try:
            one = TERMINALS.open(who, "Adding " + name, user, "local", (body.get("cols", 80), body.get("rows", 24)), run)
        except (ValueError, OSError) as e:
            return self.send(409, {"error": str(e)})
        print("%s: adding %s as %s" % (who, name, target), flush=True)
        self.send(200, {"id": one.id, "name": one.name, "user": one.user})

    def care(self, who, body, names):
        """Alerts, backups and measurements. Returns True when it was one of these."""
        what, receiver = self.path[5:], find(names[0]) if len(names) == 1 else None
        if what.startswith("manage/"):
            if self.admin(who):
                error = self.manage(who, body)
                print("%s: %s %s%s" % (who, what, body.get("name") or body.get("login") or "", " (%s)" % error if error else ""), flush=True)
                self.send(409 if error else 200, {"error": error} if error else {"ok": True})
        elif what == "add":
            if self.admin(who):
                self.adding(who, body)
        elif what == "push/on":
            try:
                self.send(200, {"id": PUSH.add(who, body["subscription"], body.get("device", ""))})
            except (KeyError, TypeError, ValueError) as e:
                self.send(409, {"error": str(e) or "This browser's answer was not understood."})
        elif what == "push/off":
            PUSH.remove(who, str(body.get("id")))
            self.send(200, {"ok": True})
        elif what == "push/test":
            error = PUSH.send("RadioOps", "Alerts work on this device.", [who], str(body.get("id")))
            self.send(409 if error else 200, {"error": error} if error else {"ok": True})
        elif what in ("backup", "restore", "measuring") and receiver is None:
            self.send(409, {"error": "No such receiver."})
        elif what == "backup":
            error = BACKUPS.make(receiver)
            self.send(409 if error else 200, {"error": "The backup did not work: " + error} if error else {"ok": True})
        elif what == "restore":
            if self.admin(who):
                self.restore(who, receiver, str(body.get("file")))
        elif what == "measuring":
            answer, error = ask(receiver, "noise-on" if body.get("on") else "noise-off", 200)
            error = error or (None if answer["ok"] else answer["error"] or "It did not work.")
            self.send(409 if error else 200, {"error": error} if error else {"ok": True})
        elif what == "beacons/now":
            error = FLEET.start_beacons(names)
            self.send(409 if error else 200, {"error": error} if error else {"ok": True})
        elif what == "lab":
            if not self.admin(who):
                return True
            if not receiver or LAB is None:
                self.send(409, {"error": "Receiver or lab unavailable."})
                return True
            try:
                action = body.get("action")
                if action == "stop":
                    LAB.schedule(receiver, None)
                elif action == "schedule":
                    LAB.schedule(receiver, pair(body))
                elif action in ("sample", "trial"):
                    if (FLEET.job and FLEET.job["running"]) or BEACONS.running:
                        raise ValueError("Wait for the update or beacon run to finish.")
                    if body.get("reference") is not None and LAB.snapshot(receiver)["plan"]:
                        raise ValueError("Stop scheduled readings before connecting the generator.")
                    if action == "trial" and not isinstance(body.get("trial"), dict):
                        raise ValueError("Missing trial settings.")
                    LAB.take(receiver, pair(body), body.get("reference"),
                             trial=body.get("trial") if action == "trial" else None)
                elif action != "history":
                    raise ValueError("Unknown lab request.")
                self.send(200, LAB.snapshot(receiver))
            except ValueError as error:
                self.send(400, {"error": str(error)})
        elif what == "measure":
            wanted = [r for r in config()["receivers"] if r["name"] in names]
            at = body.get("at")
            if not isinstance(at, int) or not 1000 <= at <= 2000000000 or not wanted:
                self.send(400, {"error": "Give a frequency in kHz."})
            else:
                with ThreadPoolExecutor(8) as pool:
                    found = list(pool.map(lambda r: ask(r, "measure", 80, at=at), wanted))
                self.send(200, {"at": at, "names": {r["name"]: a or {"error": e} for r, (a, e) in zip(wanted, found)}})
        else:
            return False
        return True

    def restore(self, who, receiver, file):
        name = receiver["name"]
        if FLEET.job and FLEET.job["running"]:
            return self.send(409, {"error": "Wait until the update is finished."})
        try:
            data = BACKUPS.read(name, file)
        except (OSError, ValueError):
            return self.send(404, {"error": "There is no such backup."})
        BACKUPS.make(receiver)      # what is there now is worth keeping too
        WATCH.expect(name, 300)
        answer, error = ask(receiver, "restore", 280, stdin=data)
        error = error or (None if answer["ok"] else answer["error"] or "It did not work.")
        HISTORY.note(name, "bad" if error else "fix", "%s restored the settings of %s%s" % (who, file[:10], ": " + error if error else ""))
        FLEET.wake.set()
        self.send(409 if error else 200, {"error": error[0].upper() + error[1:]} if error else {"ok": True})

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
        if self.care(who, body, names):
            return
        if self.path == "/api/update":
            error = FLEET.start_update(names, who)
        elif self.path == "/api/rollback":
            error = FLEET.start_update(names, who, "rollback") if len(names) == 1 else "Choose one receiver."
        elif self.path == "/api/linux":
            error = FLEET.start_update(names, who, "linux")
        elif self.path == "/api/service":
            receiver = find(names[0]) if len(names) == 1 else None
            if receiver is None:
                error = "No such receiver."
            else:
                WATCH.expect(receiver["name"], 150)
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
                WATCH.expect(receiver["name"], 150)
                answer, error = ask(receiver, self.path[5:], 90)
                if self.path == "/api/reboot" and (error or answer["ok"]):
                    # the connection may break before the answer arrives; the page shows whether it comes back
                    FLEET.rebooted[receiver["name"]], error = time.time(), None
                    WATCH.expect(receiver["name"], 420)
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
    # the page reloads itself when this changes, so an open page never talks to another version
    BUILD = hashlib.sha256(b"".join(open(os.path.join(WEB, f), "rb").read() for f, _ in sorted(set(FILES.values())))).hexdigest()[:12]
    TOKEN = secrets.token_hex(24)
    with open(os.open(HOME + "/token.new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        f.write(TOKEN)
    os.replace(HOME + "/token.new", HOME + "/token")
    HISTORY = History(HOME + "/history.db")
    TERMINALS = Terminals(HOME + "/.ssh/known_hosts")
    PUSH = Push(HOME)
    BACKUPS = Backups(HOME, fetch_backup)
    MIRROR = Mirror(HOME, BACKUPS, ask, fetch_copy)
    DECODES = Decodes(HISTORY)
    WATCH = Watch(HOME, HISTORY, tell, repair, active_settings)
    BEACONS = Beacons(os.path.join(os.path.dirname(os.path.abspath(__file__)), "beacons.csv"), HOME, HISTORY)
    # Archive failures must never prevent management, updates or repair from starting.
    FAXES = None
    try:
        FAXES = FaxArchive(HOME, ask)
    except Exception as error:
        print("fax archive startup:", error, file=sys.stderr, flush=True)
    FLEET = Fleet()
    LAB = None
    try:
        LAB = ReceiverLab(HOME, ask)
        threading.Thread(target=FLEET.lab_forever, daemon=True).start()
    except Exception as error:
        print("Receiver Lab unavailable:", error, file=sys.stderr, flush=True)
    threading.Thread(target=FLEET.chores_forever, daemon=True).start()
    threading.Thread(target=FLEET.poll_forever, daemon=True).start()
    threading.Thread(target=FLEET.fax_forever, daemon=True).start()
    if FLEET.job and FLEET.job["running"]:
        threading.Thread(target=FLEET.run_job, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
