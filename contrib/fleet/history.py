"""A week of measurements, one a minute, for the graphs."""
import os
import sqlite3
import threading
import time

KEEP = 8 * 86400
FIELDS = ("cpu", "memory", "temp", "down", "up", "listeners")


class History:
    def __init__(self, path):
        self.lock = threading.Lock()
        self.last = {}   # name -> (when, raw counters)
        self.saved = {}  # name -> when
        os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS sample (name TEXT, t INTEGER, %s, PRIMARY KEY (name, t)) WITHOUT ROWID"
                        % ", ".join(f + " REAL" for f in FIELDS))
        self.db.commit()

    def add(self, name, data, now=None):
        """Take one status answer. Returns the CPU use since the one before, in percent."""
        now = now or time.time()
        raw = {"cpu": data.get("cpu"), "net": data.get("net"), "uptime": data.get("uptime", 0)}
        with self.lock:
            then, old = self.last.get(name, (0, None))
            cpu = down = up = None
            if old and raw["cpu"] and old["cpu"] and now - then < 600 and raw["uptime"] >= old["uptime"]:
                total = raw["cpu"][1] - old["cpu"][1]
                if total <= 0:
                    return None
                cpu = max(0, min(100, 100 * (raw["cpu"][0] - old["cpu"][0]) / total))
                if raw["net"] and old["net"] and raw["net"][0] >= old["net"][0] and raw["net"][1] >= old["net"][1]:
                    down, up = [8 * (raw["net"][i] - old["net"][i]) / 1000 / (now - then) for i in (0, 1)]   # kbit/s
            if now - self.saved.get(name, 0) >= 55 or old is None:
                self.last[name] = (now, raw)
                if cpu is not None:
                    self.saved[name] = now
                    self.db.execute("INSERT OR REPLACE INTO sample VALUES (?,?,?,?,?,?,?,?)",
                                    (name, int(now), cpu, data.get("memory"), data.get("temp"), down, up, data.get("listeners")))
                    self.db.execute("DELETE FROM sample WHERE name = ? AND t < ?", (name, now - KEEP))
                    self.db.commit()
            return cpu

    def read(self, names, hours, now=None):
        now = now or time.time()
        step = max(60, int(hours * 3600 / 240))
        begin = int((now - hours * 3600) // step * step)
        out = {"from": begin, "to": now, "step": step, "names": {}}
        with self.lock:
            for name in names:
                rows = self.db.execute(
                    "SELECT t / ? * ?, %s FROM sample WHERE name = ? AND t >= ? GROUP BY 1 ORDER BY 1"
                    % ", ".join("AVG(%s)" % f for f in FIELDS), (step, step, name, begin)).fetchall()
                out["names"][name] = {"t": [r[0] for r in rows]}
                for i, field in enumerate(FIELDS):
                    out["names"][name][field] = [None if r[i + 1] is None else round(r[i + 1], 1) for r in rows]
        return out
