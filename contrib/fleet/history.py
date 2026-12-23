"""What Fleet remembers: measurements once a minute, events, who listened to what, and decodes."""
import os
import sqlite3
import threading
import time

KEEP = 8 * 86400
FIELDS = ("cpu", "memory", "temp", "down", "up", "listeners")
BANDS = [("2200m", 135e3, 138e3), ("630m", 472e3, 479e3), ("160m", 1.8e6, 2e6), ("80m", 3.5e6, 4e6), ("60m", 5.25e6, 5.45e6),
         ("40m", 7e6, 7.3e6), ("30m", 10.1e6, 10.15e6), ("20m", 14e6, 14.35e6), ("17m", 18.068e6, 18.168e6), ("15m", 21e6, 21.45e6),
         ("12m", 24.89e6, 24.99e6), ("10m", 28e6, 29.7e6), ("6m", 50e6, 54e6), ("2m", 144e6, 148e6), ("70cm", 420e6, 450e6)]


def band(freq):
    return next((name for name, low, high in BANDS if freq and low <= freq <= high), "")


class History:
    def __init__(self, path):
        self.lock = threading.Lock()
        self.last = {}   # name -> (when, raw counters)
        self.saved = {}  # name -> when
        self.waiting = []
        os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS sample (name TEXT, t INTEGER, %s, PRIMARY KEY (name, t)) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS event (t REAL, name TEXT, level TEXT, text TEXT);
            CREATE TABLE IF NOT EXISTS listen (t INTEGER, name TEXT, profile TEXT, mode TEXT, n INTEGER);
            CREATE INDEX IF NOT EXISTS listen_t ON listen (t);
            CREATE TABLE IF NOT EXISTS spot (t REAL, name TEXT, mode TEXT, call TEXT, grid TEXT, freq REAL, db REAL, country TEXT, text TEXT, band TEXT);
            CREATE INDEX IF NOT EXISTS spot_t ON spot (t);
            CREATE TABLE IF NOT EXISTS beacon (t INTEGER, name TEXT, khz REAL, ident TEXT, db REAL, sure REAL);
            CREATE INDEX IF NOT EXISTS beacon_t ON beacon (t);
            CREATE TABLE IF NOT EXISTS beaconrun (t INTEGER, name TEXT, looked INTEGER, heard INTEGER, note TEXT);
        """ % ", ".join(f + " REAL" for f in FIELDS))
        self.db.commit()
        self.cleaned = 0
        threading.Thread(target=self.flush_forever, daemon=True).start()

    # ---- measurements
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
                    for sdr in data.get("sdrs", []):
                        for mode, n in ((sdr.get("modes") or {}).items() if sdr.get("active_profile") else ()):
                            self.db.execute("INSERT INTO listen VALUES (?,?,?,?,?)", (int(now), name, sdr["active_profile"], mode, n))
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

    # ---- events
    def note(self, name, level, text):
        print("%s: %s" % (name, text), flush=True)
        with self.lock:
            self.db.execute("INSERT INTO event VALUES (?,?,?,?)", (time.time(), name, level, text))
            self.db.commit()

    def events(self, count=200):
        with self.lock:
            return [dict(zip(("t", "name", "level", "text"), r))
                    for r in self.db.execute("SELECT t, name, level, text FROM event ORDER BY t DESC LIMIT ?", (count,))]

    # ---- who listens to what; one row is one minute
    def listening(self, names, hours):
        begin, marks = int(time.time() - hours * 3600), ",".join("?" * len(names))
        with self.lock:
            ask = lambda what, more: self.db.execute("SELECT %s FROM listen WHERE t >= ? AND name IN (%s) %s" % (what, marks, more), (begin, *names)).fetchall()
            profiles = ask("name, profile, SUM(n) / 60.0", "GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 15")
            modes = ask("mode, SUM(n) / 60.0", "GROUP BY 1 ORDER BY 2 DESC LIMIT 12")
            clock = ask("CAST(strftime('%H', t, 'unixepoch', 'localtime') AS INTEGER), SUM(n) / 60.0", "GROUP BY 1")
            measured = self.db.execute("SELECT COUNT(DISTINCT t / 86400) FROM sample WHERE t >= ?", (begin,)).fetchone()[0]
        hourly = [0] * 24
        for hour, total in clock:
            hourly[hour] = round(total / max(1, min(measured, hours / 24)), 2)
        return {"profiles": [{"name": n, "profile": p, "hours": round(h, 1)} for n, p, h in profiles],
                "modes": [{"mode": m, "hours": round(h, 1)} for m, h in modes], "hourly": hourly}

    # ---- beacons
    def beacon_run(self, name, t, answer):
        with self.lock:
            heard = answer.get("heard", [])
            self.db.executemany("INSERT INTO beacon VALUES (?,?,?,?,?,?)", [(int(t), name, b["khz"], b["ident"], b["db"], b["sure"]) for b in heard])
            note = answer.get("error") or ("busy" if answer.get("busy") else "%s to %s kHz with %s" % (answer.get("low"), answer.get("high"), answer.get("profile")))
            self.db.execute("INSERT INTO beaconrun VALUES (?,?,?,?,?)", (int(t), name, answer.get("looked", 0), len(heard), note))
            self.db.commit()

    def beacons(self, names, since, until=None):
        """Per beacon what each receiver heard: times, best level, and when it was ever first heard."""
        marks, until = ",".join("?" * len(names)), until or time.time() + 9
        with self.lock:
            rows = self.db.execute("SELECT khz, ident, name, COUNT(*), MAX(db), MAX(sure), MAX(t), AVG(db) FROM beacon WHERE t >= ? AND t < ? AND name IN (%s) "
                                   "GROUP BY 1, 2, 3" % marks, (since, until, *names)).fetchall()
            first = {(k, i): t for k, i, t in self.db.execute("SELECT khz, ident, MIN(t) FROM beacon GROUP BY 1, 2")}
            runs = {n: dict(zip(("runs", "worked", "last", "note"), r)) for n, *r in self.db.execute(
                "SELECT name, COUNT(*), SUM(looked > 0), MAX(t), note FROM beaconrun WHERE t >= ? AND t < ? AND name IN (%s) GROUP BY 1" % marks, (since, until, *names))}
        out = {}
        for khz, ident, name, count, best, sure, last, mean in rows:
            one = out.setdefault((khz, ident), {"khz": khz, "ident": ident, "first": first[(khz, ident)], "names": {}})
            one["names"][name] = {"times": count, "db": round(mean, 1), "sure": sure, "last": last}
        for one in out.values():        # one weak hit may be chance; two, or a loud one, are not
            one["certain"] = sum(n["times"] for n in one["names"].values()) > 1 or max(n["sure"] for n in one["names"].values()) >= 30
        return sorted(out.values(), key=lambda b: (b["khz"], b["ident"])), runs

    # ---- decodes; they come in bursts, so they are written together
    def spot(self, row):
        with self.lock:
            self.waiting.append(row + (band(row[5]),))

    def flush_forever(self):
        while True:
            time.sleep(4)
            try:
                self.flush()
            except sqlite3.Error as e:
                print("history:", e, flush=True)

    def flush(self):
        with self.lock:
            if self.waiting:
                self.db.executemany("INSERT INTO spot VALUES (?,?,?,?,?,?,?,?,?,?)", self.waiting)
                self.waiting = []
                self.db.commit()
            if time.time() - self.cleaned > 3600:
                self.cleaned = time.time()
                for table in ("sample", "spot"):
                    self.db.execute("DELETE FROM %s WHERE t < ?" % table, (time.time() - KEEP,))
                self.db.execute("DELETE FROM listen WHERE t < ?", (time.time() - 32 * 86400,))
                self.db.execute("DELETE FROM event WHERE t < ?", (time.time() - 180 * 86400,))
                self.db.commit()

    def spots(self, names, after=0, text="", count=150):
        keys = ("id", "t", "name", "mode", "call", "grid", "freq", "db", "country", "text", "band")
        marks, words, extra = ",".join("?" * len(names)), [], ""
        if text:
            extra = " AND (call || ' ' || mode || ' ' || band || ' ' || country || ' ' || grid || ' ' || text) LIKE ? ESCAPE '!'"
            words = ["%" + text.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"]
        with self.lock:
            rows = self.db.execute("SELECT rowid, t, name, mode, call, grid, freq, db, country, text, band FROM spot WHERE rowid > ? AND name IN (%s)%s "
                                   "ORDER BY rowid DESC LIMIT ?" % (marks, extra), (after, *names, *words, count)).fetchall()
        return [dict(zip(keys, r)) for r in rows]

    def spot_table(self, names, hours):
        """Per band: decodes and different stations for each receiver, and for each pair how much stronger the
        first heard the very same transmissions."""
        begin, marks = time.time() - hours * 3600, ",".join("?" * len(names))
        with self.lock:
            rows = self.db.execute("SELECT band, name, COUNT(*), COUNT(DISTINCT NULLIF(call, '')) FROM spot WHERE t >= ? AND name IN (%s) AND band != '' "
                                   "GROUP BY 1, 2" % marks, (begin, *names)).fetchall()
            modes = self.db.execute("SELECT mode, name, COUNT(*) FROM spot WHERE t >= ? AND name IN (%s) GROUP BY 1, 2 ORDER BY 3 DESC" % marks, (begin, *names)).fetchall()
            # the same station, mode and time slot at two receivers
            heard = self.db.execute(
                "SELECT band, name, call || '|' || mode || '|' || CAST(t / 7.5 AS INTEGER), MAX(db) FROM spot "
                "WHERE t >= ? AND name IN (%s) AND band != '' AND call != '' AND db IS NOT NULL GROUP BY 1, 2, 3" % marks, (begin, *names)).fetchall() \
                if len(names) > 1 else []
        both, pairs = {}, {}
        for one_band, name, key, db in heard:
            both.setdefault((one_band, key), {})[name] = db
        for (one_band, _), values in both.items():
            for i, a in enumerate(names):
                for b in names[i + 1:]:
                    if a in values and b in values:
                        pairs.setdefault((one_band, a, b), []).append(values[a] - values[b])
        out = {}
        for one_band, name, count, calls in rows:
            out.setdefault(one_band, {})[name] = {"count": count, "calls": calls}
        order = [b[0] for b in BANDS]
        return {"bands": [{"band": b, "names": out[b]} for b in sorted(out, key=order.index)],
                "pairs": [{"band": b, "a": x, "b": y, "n": len(v), "db": round(sum(v) / len(v), 1)}
                          for (b, x, y), v in sorted(pairs.items(), key=lambda p: order.index(p[0][0])) if len(v) >= 5],
                "modes": [{"mode": m, "name": n, "count": c} for m, n, c in modes]}
