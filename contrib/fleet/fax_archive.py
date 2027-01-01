"""RadioOps' independent, read-only collection of completed receiver weather faxes."""
import base64
from collections import defaultdict
from statistics import median
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
import os
import re
import sqlite3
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


def describe_captures(items, history):
    """Include peers outside the current filter/page. Never read image blobs."""
    references, stops = defaultdict(list), defaultdict(list)

    def channel(r):
        return (r["site"], r.get("sdr"), r["frequency_hz"], r.get("station_hint"),
                r["ioc"], r["lpm"], r["width"], r["source"])

    def device(r):
        return r["site"], r.get("sdr"), r.get("profile")

    for r in history:
        if r["completion"] == "end_marker":
            references[channel(r)].append(r)
        elif r["completion"] == "interrupted" and r.get("finished_at") and r.get("sdr"):
            stops[device(r)].append((epoch(r["finished_at"]), r["frequency_hz"]))

    for item in items:
        d = item["diagnostics"] = {}
        if item.get("finished_at"):
            elapsed = epoch(item["finished_at"]) - epoch(item["received_at"])
            if elapsed >= 0:
                d["elapsed"] = round(elapsed)
            if item["completion"] == "interrupted" and item.get("sdr"):
                d["also_stopped"] = sorted({freq for end, freq in stops[device(item)]
                                            if freq != item["frequency_hz"]
                                            and abs(end - epoch(item["finished_at"])) <= 5})
        if not item["lpm"]:
            continue
        d["scan_seconds"] = round(item["height"] * 60 / item["lpm"], 1)
        # Use only earlier marker-terminated pages. Different products on a
        # channel can have very different lengths, even at identical LPM.
        rows = [r["height"] for r in references[channel(item)]
                if r["received_at"] < item["received_at"]][:20]
        if len(rows) >= 5:
            typical = median(rows)
            stable = sum(abs(n - typical) <= 0.1 * typical for n in rows)
            if stable >= 0.8 * len(rows):
                d.update(typical_rows=typical, baseline_count=len(rows),
                         typical_seconds=round(typical * 60 / item["lpm"], 1),
                         short=item["height"] < 0.8 * typical)


class FaxArchive:
    def __init__(self, home, ask, limits=(MAX_CHARTS, MAX_AGE, MAX_BYTES), clock=time.time):
        self.path = os.path.join(home, "radioops-faxes.sqlite3")
        self.ask, self.clock, self.limits = ask, clock, limits
        self.lock, self.sync_lock = threading.RLock(), threading.Lock()
        self.statuses, self.offsets = {}, {}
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
                CREATE TABLE IF NOT EXISTS seen (name TEXT, remote_id TEXT, received REAL,
                    PRIMARY KEY(name, remote_id)) WITHOUT ROWID;
            """)

    @contextmanager
    def connect(self):
        with self.lock, closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.row_factory = sqlite3.Row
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

    def summary(self, names, enabled):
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
        count, age, size = self.limits
        return dict(stats, enabled=enabled, receivers=statuses, max_count=count, max_age_days=age//86400, max_bytes=size)

    def list(self, name=None, station=None, frequency=None, source=None, limit=24, offset=0):
        filters, args = [], []
        for key, val in (("name", name), ("station", station), ("frequency", frequency), ("source", source)):
            if val is not None:
                if key == "station" and val == "unknown":
                    filters.append("station IS NULL")
                else:
                    filters.append(key + "=?")
                    args.append(val)
        where = " WHERE " + " AND ".join(filters) if filters else ""
        with self.connect() as db:
            total = db.execute("SELECT COUNT(*) FROM capture" + where, args).fetchone()[0]
            rows = db.execute("SELECT id,name,remote_id,metadata FROM capture" + where +
                              " ORDER BY received DESC,id DESC LIMIT ? OFFSET ?", (*args, limit, offset))
            items = [dict(json.loads(r["metadata"]), id=r["id"], remote_id=r["remote_id"], site=r["name"],
                          image_path="/api/faxes/image/" + r["id"]) for r in rows]
            if items:
                history = [dict(json.loads(r["metadata"]), site=r["name"]) for r in db.execute(
                    "SELECT name,metadata FROM capture ORDER BY received DESC,id DESC")]
        if items:
            describe_captures(items, history)
        return {"total": total, "limit": limit, "offset": offset, "captures": items}

    def image(self, identifier):
        if not ID.fullmatch(identifier):
            return None
        with self.connect() as db:
            row = db.execute("SELECT metadata,image FROM capture WHERE id=?", (identifier,)).fetchone()
            return (json.loads(row["metadata"])["format"], row["image"]) if row else None
