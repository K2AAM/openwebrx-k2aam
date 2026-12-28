"""RadioOps' independent, read-only collection of completed receiver weather faxes."""
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
import os
import re
import sqlite3
import statistics
import fax_quality
import threading
import time
import uuid

MIB = 1024 * 1024
MAX_IMAGE = 16 * MIB
MAX_BYTES = 1024 * MIB
MAX_CHARTS = 3000
MAX_AGE = 90 * 86400
PAGE = 100
BATCH = 8
MIN_HISTORY_SCORES = 5
ID = re.compile(r"[0-9a-f]{32}")
TEXT_FIELDS = ("station_hint", "source", "receiver", "sdr", "profile", "antenna", "completion", "format")
INT_FIELDS = ("frequency_hz", "ioc", "lpm", "width", "height", "depth", "bytes")


def epoch(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("Missing capture timezone")
    return stamp.timestamp()


def normalize(raw, now):
    if not isinstance(raw, dict) or not ID.fullmatch(str(raw.get("id", ""))):
        raise ValueError("Invalid capture ID")
    received = epoch(raw["received_at"])
    if received > now + 86400 or received < now - MAX_AGE:
        raise ValueError("Capture outside archive retention")
    data = {k: (str(raw[k])[:200] if raw.get(k) is not None else None) for k in TEXT_FIELDS}
    for key in INT_FIELDS:
        value = raw.get(key)
        if type(value) is not int or value < 0:
            raise ValueError("Invalid capture metadata")
        data[key] = value
    if (data["format"] not in ("png", "bmp") or not 0 < data["bytes"] <= MAX_IMAGE
            or not 0 < data["frequency_hz"] <= 100_000_000_000
            or not 0 < data["width"] <= 4096 or not 0 < data["height"] <= 10000):
        raise ValueError("Unsupported or oversized chart")
    data.update(id=raw["id"], received_at=datetime.fromtimestamp(received, timezone.utc).isoformat(timespec="seconds"))
    try:
        data["finished_at"] = datetime.fromtimestamp(epoch(raw["finished_at"]), timezone.utc).isoformat(timespec="seconds")
    except (KeyError, ValueError, TypeError, OverflowError):
        data["finished_at"] = None
    return received, data


class FaxArchive:
    def __init__(self, home, ask, limits=(MAX_CHARTS, MAX_AGE, MAX_BYTES), clock=time.time):
        self.path = os.path.join(home, "radioops-faxes.sqlite3")
        self.ask, self.clock, self.limits = ask, clock, limits
        self.lock, self.sync_lock = threading.RLock(), threading.Lock()
        self.statuses, self.offsets = {}, {}
        self.analysis_lock = threading.Lock()
        os.close(os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600))
        with self.connect() as db:
            db.execute("PRAGMA auto_vacuum=FULL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS capture (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, remote_id TEXT NOT NULL,
                    received REAL NOT NULL, station TEXT, frequency INTEGER NOT NULL, source TEXT,
                    metadata TEXT NOT NULL, size INTEGER NOT NULL, image BLOB NOT NULL,
                    UNIQUE(name, remote_id));
                CREATE INDEX IF NOT EXISTS fax_recent ON capture(received DESC, id DESC);
                CREATE TABLE IF NOT EXISTS fax_quality (
                    id TEXT PRIMARY KEY REFERENCES capture(id) ON DELETE CASCADE,
                    model INTEGER NOT NULL, result TEXT NOT NULL);
                DELETE FROM fax_quality WHERE NOT EXISTS (SELECT 1 FROM capture WHERE capture.id=fax_quality.id);
                CREATE TABLE IF NOT EXISTS seen (name TEXT, remote_id TEXT, received REAL,
                    PRIMARY KEY(name, remote_id)) WITHOUT ROWID;
            """)

    @contextmanager
    def connect(self):
        with self.lock, closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db

    def known(self, name, ids):
        if not ids:
            return set()
        with self.connect() as db:
            rows = db.execute("SELECT remote_id FROM seen WHERE name=? AND remote_id IN (" +
                              ",".join("?" for _ in ids) + ")", (name, *ids))
            return {row[0] for row in rows}

    def save(self, name, raw, image, now=None):
        now = self.clock() if now is None else now
        received, data = normalize(raw, now)
        if (len(image) != data["bytes"] or len(image) > self.limits[2]
                or not image.startswith(b"\x89PNG\r\n\x1a\n" if data["format"] == "png" else b"BM")):
            raise ValueError("Image does not match capture metadata")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM seen WHERE name=? AND remote_id=?", (name, data["id"])).fetchone():
                return False
            db.execute("INSERT INTO capture VALUES (?,?,?,?,?,?,?,?,?,?)",
                       (uuid.uuid4().hex, name, data["id"], received, data["station_hint"],
                        data["frequency_hz"], data["source"], json.dumps(data), len(image), image))
            db.execute("INSERT INTO seen VALUES (?,?,?)", (name, data["id"], received))
            self.prune_db(db, now)
        return True

    def prune_db(self, db, now):
        count, age, size = self.limits
        db.execute("DELETE FROM capture WHERE received<?", (now - age,))
        db.execute("DELETE FROM seen WHERE received<?", (now - age,))
        total, remove = 0, []
        for i, row in enumerate(db.execute("SELECT id,size FROM capture ORDER BY received DESC,id DESC")):
            total += row["size"]
            if i >= count or total > size:
                remove.append((row["id"],))
        db.executemany("DELETE FROM capture WHERE id=?", remove)
        # Cap ID history as well, without forgetting any retained images.
        db.execute("""DELETE FROM seen WHERE (name,remote_id) IN (
            SELECT name,remote_id FROM seen ORDER BY received DESC LIMIT -1 OFFSET 50000)
            AND NOT EXISTS (SELECT 1 FROM capture WHERE capture.name=seen.name AND capture.remote_id=seen.remote_id)""")

    def prune(self):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self.prune_db(db, self.clock())

    def _status(self, name, **values):
        with self.lock:
            self.statuses[name] = dict(self.statuses.get(name, {}), **values)

    def _request(self, receiver, kind, **params):
        answer, error = self.ask(receiver, "fax", 35, kind=kind, **params)
        if error or not isinstance(answer, dict) or answer.get("error"):
            message = answer.get("error", "Invalid fax response") if isinstance(answer, dict) else "Invalid fax response"
            raise RuntimeError(str(error or message)[:160])
        return answer

    def _page(self, receiver, offset, budget, now):
        name = receiver["name"]
        result = self._request(receiver, "captures", offset=offset)
        rows, total = result.get("captures"), result.get("total")
        if (result.get("api_version") != 1 or not isinstance(rows, list) or len(rows) > PAGE
                or type(total) is not int or total < 0):
            raise ValueError("Unsupported archive API")
        ids = [r["id"] for r in rows if isinstance(r, dict) and ID.fullmatch(str(r.get("id", "")))]
        known = self.known(name, ids)
        added = attempted = skipped = 0
        for row in rows:
            try:
                received, data = normalize(row, now)
                if received < now - self.limits[1] or data["bytes"] > self.limits[2]:
                    skipped += 1
                    continue
            except (ValueError, KeyError, TypeError, OverflowError):
                skipped += 1
                continue
            if data["id"] in known:
                continue
            if attempted >= budget:
                return added, attempted, skipped, False, total
            attempted += 1
            try:
                packet = self._request(receiver, "image", id=data["id"])
                encoded = packet.get("image", "")
                if not isinstance(encoded, str) or len(encoded) > 4 * ((MAX_IMAGE + 2) // 3):
                    raise ValueError("Oversized image")
                image = base64.b64decode(encoded, validate=True)
                added += self.save(name, row, image, now)
                known.add(data["id"])
            except (RuntimeError, ValueError, OSError, sqlite3.Error):
                # The capture may have expired on the receiver. Retry on a future sweep.
                skipped += 1
        return added, attempted, skipped, True, total

    def sync_one(self, receiver):
        name, now = receiver["name"], self.clock()
        try:
            status = self._request(receiver, "status")
            if status.get("api_version") != 1:
                raise ValueError("Unsupported archive API")
            # The status is bounded by the agent, and never passed into command execution.
            status = {key: status.get(key) for key in
                      ("utc", "scheduler_enabled", "background_enabled", "archive_enabled", "archive", "active_decoders", "windows")}
            added, used, skipped, complete, total = self._page(receiver, 0, BATCH, now)
            if complete and used < BATCH and total > PAGE:
                with self.lock:
                    offset = self.offsets.get(name, PAGE)
                if offset >= min(10000, total):
                    offset = PAGE
                more, _, misses, done, total = self._page(receiver, offset, BATCH-used, now)
                added += more
                skipped += misses
                with self.lock:
                    self.offsets[name] = (offset + PAGE if done and offset + PAGE < min(10000, total) else
                                          PAGE if done else offset)
            self._status(name, state="ready", checked=now, last_success=now, error=None, remote=status,
                         added=added, skipped=skipped)
        except (RuntimeError, ValueError, OSError, sqlite3.Error) as error:
            message = str(error)
            self._status(name, state="unavailable", checked=now,
                         error=("Update this receiver to Weather Fax v2 and RadioOps."
                                if "unknown request" in message or "404" in message else message[:160]))

    def sync(self, receivers, online, enabled=True):
        # Never hold the database lock across SSH or block the existing health polling loop.
        if not self.sync_lock.acquire(blocking=False):
            return
        try:
            self.prune()
            if not enabled:
                return
            names = {r["name"] for r in receivers}
            with self.lock:
                self.statuses = {n: s for n, s in self.statuses.items() if n in names}
            for r in receivers:
                if r["name"] not in online:
                    self._status(r["name"], state="offline", checked=self.clock(), error="Receiver not reachable")
            with ThreadPoolExecutor(max_workers=3) as pool:
                list(pool.map(self.sync_one, (r for r in receivers if r["name"] in online)))
        finally:
            self.sync_lock.release()

    def analyze_pending(self, limit=4, allowed=lambda: True):
        """Backfill incrementally, never hold the archive lock while decoding."""
        if not fax_quality.decoder_available() or not self.analysis_lock.acquire(blocking=False):
            return 0
        done = 0
        try:
            for _ in range(min(4, max(0, limit))):
                if not allowed():
                    break
                with self.connect() as db:
                    row = db.execute("""SELECT c.id,c.metadata,c.image FROM capture c
                        LEFT JOIN fax_quality q ON q.id=c.id AND q.model=?
                        WHERE q.id IS NULL ORDER BY c.received DESC,c.id DESC LIMIT 1""",
                        (fax_quality.MODEL,)).fetchone()
                if row is None:
                    break
                try:
                    result = fax_quality.analyze(row["image"], json.loads(row["metadata"]))
                except FileNotFoundError:
                    break
                except (ValueError, OSError) as error:
                    result = {"model": fax_quality.MODEL, "state": "error", "reason": str(error)[:180]}
                with self.connect() as db:
                    db.execute("""INSERT OR REPLACE INTO fax_quality(id,model,result)
                        SELECT id,?,? FROM capture WHERE id=?""",
                        (fax_quality.MODEL, json.dumps(result), row["id"]))
                done += 1
        finally:
            self.analysis_lock.release()
        return done

    @staticmethod
    def _quality(raw, public=True):
        result = json.loads(raw) if raw else {"model": fax_quality.MODEL, "state": "pending"}
        if public:
            result["matchable"] = bool(result.pop("fingerprint", None))
        return result

    def _item(self, row):
        return dict(json.loads(row["metadata"]), id=row["id"], remote_id=row["remote_id"], site=row["name"],
                    image_path="/api/faxes/image/" + row["id"], quality=self._quality(row["result"]))

    def summary(self, names, enabled, analysis_enabled=True):
        midnight = int(self.clock() // 86400) * 86400
        with self.connect() as db:
            stats = dict(db.execute("""SELECT COUNT(*) count, COALESCE(SUM(size),0) bytes,
                COALESCE(SUM(received>=?),0) today, MAX(received) latest FROM capture""", (midnight,)).fetchone())
            counts = {row["name"]: dict(row) for row in db.execute("""SELECT name, COUNT(*) count,
                COALESCE(SUM(received>=?),0) today, MAX(received) latest FROM capture GROUP BY name""", (midnight,))}
            statuses = [{**({"state": "waiting", "checked": None, **self.statuses.get(name, {})}
                            if name in names else {"state": "archived", "checked": None}),
                         **{"name": name, "local": counts.get(name, {"count": 0, "today": 0, "latest": None})}}
                        for name in sorted(set(names) | set(counts))]
            quality = {"model": fax_quality.MODEL, "scored": 0, "failed": 0,
                       "pending": stats["count"], "enabled": analysis_enabled,
                       "available": fax_quality.decoder_available()}
            for row in db.execute("SELECT q.result FROM fax_quality q JOIN capture c ON c.id=q.id WHERE q.model=?",
                                  (fax_quality.MODEL,)):
                result = self._quality(row["result"])
                quality["scored" if result["state"] == "scored" else "failed"] += 1
                quality["pending"] -= 1
        count, age, size = self.limits
        return dict(stats, enabled=enabled, receivers=statuses, max_count=count, max_age_days=age//86400,
                    max_bytes=size, quality=quality)

    @staticmethod
    def _filters(name=None, station=None, frequency=None, source=None):

        filters, args = [], []
        for key, val in (("name", name), ("station", station), ("frequency", frequency), ("source", source)):
            if val is not None:
                if key == "station" and val == "unknown":
                    filters.append("c.station IS NULL")
                else:
                    filters.append("c." + key + "=?")
                    args.append(val)
        return filters, args

    def list(self, name=None, station=None, frequency=None, source=None, limit=24, offset=0):
        filters, args = self._filters(name, station, frequency, source)
        where = " WHERE " + " AND ".join(filters) if filters else ""
        with self.connect() as db:
            total = db.execute("SELECT COUNT(*) FROM capture c" + where, args).fetchone()[0]
            rows = db.execute("""SELECT c.id,c.name,c.remote_id,c.metadata,q.result FROM capture c
                              LEFT JOIN fax_quality q ON q.id=c.id AND q.model=?""" + where +
                              " ORDER BY c.received DESC,c.id DESC LIMIT ? OFFSET ?", (fax_quality.MODEL, *args, limit, offset))
            items = [self._item(r) for r in rows]
        return {"total": total, "limit": limit, "offset": offset, "captures": items}

    def matches(self, identifier):
        if not ID.fullmatch(identifier):
            return None
        query = """SELECT c.id,c.name,c.remote_id,c.received,c.station,c.frequency,c.metadata,q.result
            FROM capture c LEFT JOIN fax_quality q ON q.id=c.id AND q.model=?"""
        with self.connect() as db:
            row = db.execute(query + " WHERE c.id=?", (fax_quality.MODEL, identifier)).fetchone()
            if row is None:
                return None
            rows = list(db.execute(query + """ WHERE c.id!=? AND c.received BETWEEN ? AND ?
                AND c.station IS ? AND (? IS NOT NULL OR c.frequency=?)
                AND (c.name!=? OR c.frequency!=?) AND q.result IS NOT NULL
                ORDER BY ABS(c.received-?),c.id LIMIT 64""",
                (fax_quality.MODEL, identifier, row["received"]-fax_quality.MATCH_SECONDS,
                 row["received"]+fax_quality.MATCH_SECONDS, row["station"], row["station"],
                 row["frequency"], row["name"], row["frequency"], row["received"])))
        def internal(r):
            return dict(r, metadata=json.loads(r["metadata"]), quality=self._quality(r["result"], public=False))
        anchor = internal(row)
        candidates = [(fax_quality.likely_match(anchor, internal(r)), r) for r in rows]
        candidates = sorted(((v,r) for v,r in candidates if v is not None), key=lambda x: -x[0])
        group = [(None,row)]
        for v,r in candidates:
            if len(group) == 4:
                break
            if all(fax_quality.likely_match(internal(g), internal(r)) is not None for _,g in group):
                group.append((v,r))
        items = [dict(self._item(r), similarity=v) for v,r in group]
        items.sort(key=lambda i: -(i["quality"].get("score") or 0))
        best = None
        reason = "No confident match in the archive."
        if len(items) > 1:
            if items[0]["quality"]["score"] - items[1]["quality"]["score"] >= 5:
                best = items[0]["id"]
                reason = "Highest estimated image quality among likely matches."
            else:
                reason = "Likely matches have similar quality; compare them manually."
        return {"model": fax_quality.MODEL, "anchor": identifier, "candidates": items,
                "recommended_id": best, "reason": reason}

    def heatmap(self, days=7, name=None, station=None, frequency=None, source=None):
        if days not in (7, 30, 90):
            raise ValueError("Invalid analysis period")
        filters, args = self._filters(name, station, frequency, source)
        filters.append("c.received>=?")
        args.append(self.clock()-days*86400)
        bins, channels, paths = {}, {}, {}
        with self.connect() as db:
            rows = list(db.execute("""SELECT c.name,c.station,c.frequency,c.received,c.metadata,q.result FROM capture c
                LEFT JOIN fax_quality q ON q.id=c.id AND q.model=? WHERE """ + " AND ".join(filters),
                (fax_quality.MODEL,*args)))
        # Summarize outside the DB lock. The archive itself is bounded by retention.
        for r in rows:
            result = self._quality(r["result"], public=False)
            score = result.get("score") if result["state"] == "scored" else None
            hour = int(r["received"]//7200)%12
            cells = bins.setdefault(r["frequency"], [[] for _ in range(12)])
            cells[hour].append(score)
            meta = json.loads(r["metadata"])
            channel = (r["station"], r["frequency"])
            path = (*channel, r["name"], meta.get("sdr"), meta.get("profile"), meta.get("antenna"))
            for collection, key in ((channels, channel), (paths, path)):
                collection.setdefault(key, []).append((hour, score, result["state"]))

        def cell_stats(cell):
            scores = [v for v in cell if v is not None]
            return {"count": len(cell), "scored": len(scores),
                    "median": round(statistics.median(scores)) if scores else None}

        rows = [{"frequency_hz": f, "cells": [cell_stats(cell) for cell in cells]}
                for f, cells in bins.items()]
        rows.sort(key=lambda r: (-sum(c["count"] for c in r["cells"]),r["frequency_hz"]))

        def summarize(groups, fields):
            items = []
            for key, samples in groups.items():
                stats = cell_stats([score for _,score,_ in samples])
                scores = [score for _,score,_ in samples if score is not None]
                hours = [cell_stats([score for h,score,_ in samples if h == hour])
                         for hour in range(12)]
                # Require repeated observations before highlighting a UTC slot;
                # if multiple qualify with identical medians, show no unique best.
                qualified = [(h,c) for h,c in enumerate(hours) if c["scored"] >= MIN_HISTORY_SCORES]
                qualified.sort(key=lambda hc: -hc[1]["median"])
                best = qualified[0] if qualified and (len(qualified)==1 or
                       qualified[0][1]["median"]>qualified[1][1]["median"]) else None
                items.append(dict(zip(fields,key), **stats,
                    good=sum(score>=80 for score in scores),
                    fair=sum(55<=score<80 for score in scores),
                    poor=sum(score<55 for score in scores),
                    unavailable=sum(state=="error" for _,_,state in samples),
                    pending=sum(state=="pending" for _,_,state in samples),
                    best_hour=best[0]*2 if best else None,
                    best_hour_scored=best[1]["scored"] if best else None))
            # Rank adequately sampled rows first, then by observed median.
            # Counts and all quality bands remain visible; no inferred success rate.
            items.sort(key=lambda i: (i["scored"]<MIN_HISTORY_SCORES,
                                     -(i["median"] if i["median"] is not None else -1),
                                     -i["scored"], tuple(str(i[f] or "") for f in fields)))
            return items[:64], len(items)>64

        channel_rows, channel_truncated = summarize(channels, ("station", "frequency_hz"))
        path_rows, path_truncated = summarize(paths, ("station", "frequency_hz", "receiver", "sdr", "profile", "antenna"))
        return {"days": days, "model": fax_quality.MODEL, "hours": list(range(0,24,2)),
                "rows": sorted(rows[:64],key=lambda r:r["frequency_hz"]), "truncated": len(rows)>64,
                "min_scores": MIN_HISTORY_SCORES,
                "channels": channel_rows, "channels_truncated": channel_truncated,
                "receiver_paths": path_rows, "receiver_paths_truncated": path_truncated}

    def image(self, identifier):
        if not ID.fullmatch(identifier):
            return None
        with self.connect() as db:
            row = db.execute("SELECT metadata,image FROM capture WHERE id=?", (identifier,)).fetchone()
            return (json.loads(row["metadata"])["format"], row["image"]) if row else None
