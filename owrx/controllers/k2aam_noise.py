"""K2AAM: read-only summary of the noise logger's database for the Prop panel's Noise tab.

The logger (contrib/noise-logger) is a separate service that writes /var/lib/k2aam-noise/noise.db.
This only reads it. Missing database -> {"available": false}.
"""
from owrx.controllers import Controller
from statistics import median
import json
import os
import sqlite3
import time

DB_PATH = "/var/lib/k2aam-noise/noise.db"
METRICS = ("floor", "activity", "hum")


class K2aamNoiseController(Controller):
    def indexAction(self):
        try:
            data = self.summary()
        except Exception as e:
            data = {"available": False, "error": str(e)[:200]}
        self.send_response(json.dumps(data), content_type="application/json", headers={"Cache-Control": "no-cache"})

    def summary(self):
        if not os.path.exists(DB_PATH):
            return {"available": False}
        query = self.request.query
        try:
            days = min(30, max(1, int(query.get("days", ["7"])[0])))
        except ValueError:
            days = 7
        now = int(time.time())
        since = now - days * 86400
        recent_since = now - 48 * 3600
        db = sqlite3.connect("file:{}?mode=ro".format(DB_PATH), uri=True, timeout=2)
        try:
            last = db.execute("SELECT ts, status FROM sweep ORDER BY ts DESC LIMIT 1").fetchone()
            sweeps = db.execute("SELECT COUNT(*) FROM sweep WHERE ts >= ? AND status = 'ok'", (since,)).fetchone()[0]
            rows = db.execute(
                "SELECT ts, band, floor_db, activity, hum_db FROM band WHERE ts >= ? ORDER BY ts", (since,)
            ).fetchall()
        finally:
            db.close()

        bands = []
        cells = {}      # band -> metric -> hour -> [values]
        recent = {}     # band -> [[ts, floor, activity, hum], ...]
        for ts, band, floor, activity, hum in rows:
            if band not in cells:
                bands.append(band)
                cells[band] = {m: [[] for _ in range(24)] for m in METRICS}
                recent[band] = []
            hour = time.localtime(ts).tm_hour
            for m, v in zip(METRICS, (floor, activity, hum)):
                if v is not None:
                    cells[band][m][hour].append(v)
            if ts >= recent_since:
                recent[band].append([ts, floor, activity, hum])

        def med(values, digits):
            return round(median(values), digits) if values else None

        hourly = {}
        reference = {}
        for band in bands:
            allfloor = [v for h in cells[band]["floor"] for v in h]
            reference[band] = med(allfloor, 2)
            hourly[band] = {
                "floor": [med(h, 2) for h in cells[band]["floor"]],
                "activity": [med(h, 4) for h in cells[band]["activity"]],
                "hum": [med(h, 2) for h in cells[band]["hum"]],
                "n": [len(h) for h in cells[band]["floor"]],
            }
        lt = time.localtime(now)
        return {
            "available": True,
            "days": days,
            "now": now,
            "tz": time.strftime("%Z", lt),
            "tz_offset_min": lt.tm_gmtoff // 60,
            "last_sweep": {"ts": last[0], "status": last[1]} if last else None,
            "sweeps": sweeps,
            "bands": bands,
            "floor_ref": reference,
            "hourly": hourly,
            "recent": recent,
        }
