"""Nightly copies of every receiver's settings, kept on the control machine."""
import hashlib
import io
import json
import os
import re
import tarfile
import threading
import time

GOOD = re.compile(r"\d{4}-\d\d-\d\d_\d{6}\.tgz")
DAYS, MONTHS = 14, 6


def look(data):
    """What makes one backup differ from another, and its settings. Fails if it is not a whole backup."""
    print_, settings = hashlib.sha256(), None
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for m in tar:
            content = tar.extractfile(m).read() if m.isfile() else b""
            print_.update(b"%s\0%o\0%s" % (m.name.encode(), m.mode, hashlib.sha256(content).digest()))
            if m.name == "var/lib/openwebrx/settings.json":
                settings = json.loads(content)
    if settings is None:
        raise ValueError("it holds no settings.json")
    return print_.hexdigest(), settings


class Backups:
    def __init__(self, home, fetch):
        self.home, self.fetch, self.lock, self.settings = home + "/backups", fetch, threading.Lock(), {}
        self.busy = {}
        os.makedirs(self.home, mode=0o700, exist_ok=True)

    def folder(self, name):
        return os.path.join(self.home, name)

    def about(self, name):
        try:
            with open(self.folder(name) + "/last.json") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {"ok": 0, "tried": 0, "error": "", "print": ""}

    def files(self, name):
        try:
            found = sorted((f for f in os.listdir(self.folder(name)) if GOOD.fullmatch(f)), reverse=True)
        except OSError:
            return []
        return [{"file": f, "at": time.mktime(time.strptime(f[:17], "%Y-%m-%d_%H%M%S")),
                 "size": os.path.getsize(self.folder(name) + "/" + f)} for f in found]

    def read(self, name, file):
        if not GOOD.fullmatch(file):
            raise ValueError("no such backup")
        with open(self.folder(name) + "/" + file, "rb") as f:
            return f.read()

    def make(self, receiver):
        """Returns None, or why it did not work."""
        name = receiver["name"]
        with self.lock:
            busy = self.busy.setdefault(name, threading.Lock())
        with busy:
            about = self.about(name)
            about["tried"] = time.time()
            try:
                data = self.fetch(receiver)
                mark, settings = look(data)
                os.makedirs(self.folder(name), mode=0o700, exist_ok=True)
                files = self.files(name)
                if mark != about["print"] or not files:         # unchanged settings need no second copy
                    path = self.folder(name) + "/" + time.strftime("%Y-%m-%d_%H%M%S") + ".tgz"
                    with open(os.open(path + ".new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
                        f.write(data)
                        f.flush()
                        os.fsync(f.fileno())
                    os.replace(path + ".new", path)
                    self.tidy(name)
                about.update(ok=time.time(), error="", print=mark, since=0, told=False)
                self.settings[name] = settings
            except Exception as e:
                about["error"] = str(e)[:200] or type(e).__name__
                about["since"] = about.get("since") or time.time()
            self.write(name, about)
            return about["error"] or None

    def write(self, name, about):
        os.makedirs(self.folder(name), mode=0o700, exist_ok=True)
        with open(self.folder(name) + "/last.new", "w") as f:
            json.dump(about, f)
        os.replace(self.folder(name) + "/last.new", self.folder(name) + "/last.json")

    def complain(self, name):
        """True once, when backups have failed for a day and a half."""
        about = self.about(name)
        if about.get("told") or time.time() - (about.get("since") or time.time()) < 36 * 3600:
            return False
        about["told"] = True
        self.write(name, about)
        return True

    def adopt(self, name, file, data):
        """Take in a copy that another machine kept for us."""
        if not GOOD.fullmatch(file) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,30}", name):
            return
        look(data)
        os.makedirs(self.folder(name), mode=0o700, exist_ok=True)
        with open(os.open(self.folder(name) + "/" + file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
            f.write(data)
        self.tidy(name)

    def tidy(self, name):
        """The newest fourteen, and the last of each of the six months before."""
        files, months = [f["file"] for f in self.files(name)], []
        for file in files[DAYS:]:
            if file[:7] in months or len(months) >= MONTHS:
                os.unlink(self.folder(name) + "/" + file)
            else:
                months.append(file[:7])

    def known_settings(self, name):
        """The receiver's settings.json as of its last backup."""
        if name not in self.settings:
            files = self.files(name)
            if not files:
                return {}
            try:
                self.settings[name] = look(self.read(name, files[0]["file"]))[1]
            except Exception:
                return {}
        return self.settings[name]

    def due(self, name, now=None):
        about, now = self.about(name), now or time.time()
        if now - about["tried"] < 3600:
            return False
        if not about["ok"]:
            return True
        here = time.localtime(now)
        return here.tm_hour >= 3 and time.localtime(about["ok"])[:3] != here[:3]
