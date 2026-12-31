"""RadioOps measurements. Only the control host stores schedules and results."""
import hashlib
import json
import math
import os
import sqlite3
import threading
import time
from contextlib import closing


def identity(receiver):
    return hashlib.sha256(json.dumps([receiver["name"], receiver["host"]]).encode()).hexdigest()


def pair(body):
    at, quiet = body.get("at"), body.get("quiet")
    if not all(type(h) is int and 10000 <= h <= 30000000 for h in (at, quiet)):
        raise ValueError("Use frequencies from 10 to 30000 kHz.")
    if abs(at - quiet) < 6000:
        raise ValueError("Use channels at least 6 kHz apart.")
    return at, quiet


def reference(result, level):
    if type(level) not in (float, int) or not -120 <= level <= -40:
        raise ValueError("Enter the known input level from −120 to −40 dBm.")
    if result["delta"] < 15:
        raise ValueError("Reference less than 15 dB above the comparison channel.")
    if result.get("held"):
        raise ValueError("The Gain button holds a temporary gain. Go back to the station's setting, or save this gain in Settings, then calibrate.")
    try:
        fixed = 20 <= float(result.get("ifgr")) <= 59
    except (TypeError, ValueError):
        fixed = False
    if not fixed:
        raise ValueError("Set manual IF reduction before calibration.")
    return round(level - result["signal"], 1)


class ReceiverLab:
    def __init__(self, home, ask):
        self.ask = ask
        self.path = os.path.join(home, "receiver-lab.sqlite3")
        self.lock = threading.Lock()
        self.skipped = {}
        os.close(os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600))
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS runs (site TEXT, t REAL, result TEXT);
                CREATE INDEX IF NOT EXISTS by_site ON runs(site,t);
                CREATE TABLE IF NOT EXISTS plans (site TEXT PRIMARY KEY, at_hz INTEGER, quiet INTEGER, due REAL);
            """)

    def snapshot(self, receiver):
        site = identity(receiver)
        with closing(sqlite3.connect(self.path)) as db:
            plan = db.execute("SELECT at_hz,quiet FROM plans WHERE site=?", (site,)).fetchone()
            rows = db.execute("SELECT result FROM runs WHERE site=? AND t>? ORDER BY t DESC LIMIT 3000",
                              (site, time.time()-30*86400))
            return dict(plan=plan, skipped=self.skipped.get(site), rows=[json.loads(row[0]) for row in rows])

    def schedule(self, receiver, channels):
        site = identity(receiver)
        with closing(sqlite3.connect(self.path)) as db, db:
            self.skipped.pop(site, None)
            db.execute("DELETE FROM plans WHERE site=?", (site,))
            if channels:
                db.execute("INSERT INTO plans VALUES (?,?,?,?)", (site, *channels, 0))

    def take(self, receiver, channels, level=None, scheduled=False, trial=None):
        if not self.lock.acquire(False):
            raise ValueError("A measurement is running. Try again shortly.")
        try:
            at, quiet = channels
            site, now = identity(receiver), time.time()
            if trial is not None:
                if (not isinstance(trial, dict) or level is not None or scheduled
                        or type(trial.get("total")) is not int or trial["total"] not in (6, 9, 12, 15, 18)
                        or type(trial.get("rf")) is not int or not 0 <= trial["rf"] <= 27
                        or type(trial.get("ig")) is not int or not 20 <= trial["ig"] <= 59):
                    raise ValueError("Invalid trial settings.")
                snap = self.snapshot(receiver)
                if snap["plan"]:
                    raise ValueError("Stop logging before a sweep.")
                base = next((r for r in snap["rows"] if not r.get("trial")), None)
                if (not base or base.get("reference") is not None or base.get("held")
                        or base["t"] != trial.get("base") or now-base["t"] > 1200
                        or (base["at"], base["quiet"]) != channels):
                    raise ValueError("Measure a fresh on-air baseline at station gain first.")
                context = [base.get(k) for k in ("key","center","rate","port","ifgr","rfgr")]
                params = dict(rf=trial["rf"], ig=trial["ig"], context=context)
                answer, error = self.ask(receiver, "lab-trial", 40, at=at, quiet=quiet, trial=params)
            else:
                answer, error = self.ask(receiver, "lab", 40, at=at, quiet=quiet)
            if error or not isinstance(answer, dict):
                raise ValueError("Update this receiver's agent." if "unknown request" in str(error) else error or "No reading.")
            if answer.get("error"):
                raise ValueError(str(answer["error"])[:180])
            if not all(type(answer.get(k)) in (float, int) and math.isfinite(answer[k])
                       for k in ("signal", "noise", "delta")):
                raise ValueError("Invalid meter data.")
            entry = dict(answer, at=at, quiet=quiet, t=now, scheduled=scheduled)
            if trial is not None:
                if (any(answer.get(k) != base.get(k) for k in ("key", "center", "rate", "port"))
                        or answer.get("ifgr") != params["ig"] or answer.get("rfgr") != params["rf"]):
                    raise ValueError("Unexpected trial settings.")
                entry.update(trial=base["t"], total=trial["total"], held=True)
            if level is not None:
                entry.update(reference=level, correction=reference(answer, level))
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute("INSERT INTO runs VALUES (?,?,?)", (site, now, json.dumps(entry, allow_nan=False)))
                db.execute("DELETE FROM runs WHERE rowid IN (SELECT rowid FROM runs WHERE site=? ORDER BY t DESC LIMIT -1 OFFSET 3000)", (site,))
            return entry
        finally:
            self.lock.release()

    def poll(self, receivers):
        job = self.due(receivers)
        if job:
            receiver, channels = job
            site = identity(receiver)
            try:
                self.take(receiver, channels, scheduled=True)
                self.skipped.pop(site, None)
            except ValueError as error:
                self.skipped[site] = str(error)

    def due(self, receivers):
        now = time.time()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM runs WHERE t<?", (now-30*86400,))
            for receiver in receivers:
                site = identity(receiver)
                row = db.execute("SELECT at_hz,quiet FROM plans WHERE site=? AND due<=?", (site, now)).fetchone()
                if row:
                    db.execute("UPDATE plans SET due=? WHERE site=?", (now+900, site))
                    return receiver, row
