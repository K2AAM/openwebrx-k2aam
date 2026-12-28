"""Persistent, independently retained weather fax archive (standard library only)."""

from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
import logging
import sqlite3
import threading
import uuid

from owrx.config import Config
from owrx.config.core import CoreConfig
from owrx.faxschedule import STATIONS

logger = logging.getLogger(__name__)
MIB = 1024 * 1024
DEFAULT_LIMITS = (1000, 90, 512)
ARCHIVE_LOCK = threading.RLock()


def utc_string(value):
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def station_hint(frequency):
    """A frequency association, not RF identification of the transmitting station."""
    matches = [code for code, station in STATIONS.items()
               if any(frequency in frequencies for frequencies, _, _ in station["windows"])]
    return matches[0] if len(matches) == 1 else None


def source_context(source):
    """Read only public-facing SDR labels; never include device arguments or IDs."""
    result = {}
    for key, getter in (("sdr", source.getName), ("profile", source.getProfileName),
                        ("antenna", lambda: source.getProps()["antenna"])):
        try:
            value = getter()
            if isinstance(value, str) and value:
                result[key] = value[:200]
        except (KeyError, TypeError, AttributeError):
            pass
    return result


def archive_limits(config):
    result = []
    for key, default, lo, hi in zip(
        ("fax_archive_max_files", "fax_archive_max_age_days", "fax_archive_max_mib"),
        DEFAULT_LIMITS, (1, 1, 16), (10000, 3650, 16384)
    ):
        value = config[key]
        result.append(value if type(value) is int and lo <= value <= hi else default)
    return tuple(result)


class WeatherFaxStore:
    """Images and metadata in one atomic SQLite transaction; no orphan sidecars.

    The byte limit is for stored image payloads. SQLite uses a small amount of
    additional index/page space and transient rollback-journal disk space.
    """

    fields = ("id", "received_at", "finished_at", "frequency_hz", "station_hint",
              "source", "receiver", "sdr", "profile", "antenna", "ioc", "lpm",
              "width", "height", "depth", "completion", "format", "bytes")

    def __init__(self, directory):
        self.path = Path(directory) / "weatherfax.sqlite3"

    @staticmethod
    def current():
        return WeatherFaxStore(CoreConfig().get_data_directory())

    @contextmanager
    def connect(self):
        with ARCHIVE_LOCK, closing(sqlite3.connect(str(self.path), timeout=10)) as db:
            db.row_factory = sqlite3.Row
            # Must be set before creating tables, and persists in the DB.
            db.execute("PRAGMA auto_vacuum = FULL")
            db.execute("""CREATE TABLE IF NOT EXISTS captures (
                id TEXT PRIMARY KEY, received_at TEXT NOT NULL, finished_at TEXT NOT NULL,
                frequency_hz INTEGER NOT NULL, station_hint TEXT, source TEXT NOT NULL,
                receiver TEXT, sdr TEXT, profile TEXT, antenna TEXT,
                ioc INTEGER NOT NULL, lpm INTEGER NOT NULL,
                width INTEGER NOT NULL, height INTEGER NOT NULL, depth INTEGER NOT NULL,
                completion TEXT NOT NULL, format TEXT NOT NULL, bytes INTEGER NOT NULL,
                image BLOB NOT NULL
            )""")
            db.execute("CREATE INDEX IF NOT EXISTS fax_received ON captures(received_at DESC, id DESC)")
            with db:
                yield db

    def _prune(self, db, limits, now):
        count, days, mib = limits
        cutoff = utc_string(now - timedelta(days=days))
        db.execute("DELETE FROM captures WHERE received_at < ?", (cutoff,))
        # Read metadata only, never BLOBs. Keep newest first, independently
        # enforcing both count and cumulative image-byte budgets.
        rows = db.execute("SELECT id, bytes FROM captures ORDER BY received_at DESC, id DESC")
        total = 0
        remove = []
        for index, row in enumerate(rows):
            total += row["bytes"]
            if index >= count or total > mib * MIB:
                remove.append((row["id"],))
        db.executemany("DELETE FROM captures WHERE id = ?", remove)

    def prune(self, limits, now=None):
        if not self.path.exists():
            return
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._prune(db, limits, now or datetime.now(timezone.utc))

    def save(self, path, metadata, limits, now=None):
        now = now or datetime.now(timezone.utc)
        path = Path(path)
        fmt = path.suffix.lower()[1:]
        if fmt not in ("png", "bmp"):
            raise ValueError("Unsupported weather fax image format")
        if path.stat().st_size > limits[2] * MIB:
            raise ValueError("Weather fax exceeds archive byte limit")
        data = path.read_bytes()
        if not data or len(data) > limits[2] * MIB:
            raise ValueError("Empty or oversized weather fax")
        record = dict(metadata, id=uuid.uuid4().hex, finished_at=utc_string(now),
                      format=fmt, bytes=len(data))
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO captures (" + ", ".join(self.fields) + ", image) VALUES (" +
                       ", ".join("?" for _ in range(len(self.fields) + 1)) + ")",
                       [record.get(key) for key in self.fields] + [data])
            self._prune(db, limits, now)
        return record["id"]

    def list(self, limit=24, offset=0, station=None, frequency=None, source=None):
        limit = min(100, max(1, int(limit)))
        offset = max(0, int(offset))
        if not self.path.exists():
            return {"total": 0, "limit": limit, "offset": offset, "captures": []}
        where, args = [], []
        for key, value in (("station_hint", station), ("frequency_hz", frequency), ("source", source)):
            if value is not None:
                if key == "station_hint" and value == "unknown":
                    where.append("station_hint IS NULL")
                else:
                    where.append(key + " = ?")
                    args.append(value)
        clause = " WHERE " + " AND ".join(where) if where else ""
        with self.connect() as db:
            total = db.execute("SELECT COUNT(*) FROM captures" + clause, args).fetchone()[0]
            rows = db.execute("SELECT " + ", ".join(self.fields) + " FROM captures" + clause +
                              " ORDER BY received_at DESC, id DESC LIMIT ? OFFSET ?",
                              args + [limit, offset])
            return {"total": total, "limit": limit, "offset": offset,
                    "captures": [dict(row) for row in rows]}

    def image(self, capture_id):
        if not self.path.exists():
            return None
        with self.connect() as db:
            row = db.execute("SELECT format, image FROM captures WHERE id = ?", (capture_id,)).fetchone()
            return (row["format"], row["image"]) if row else None

    def stats(self, now=None):
        if not self.path.exists():
            return {"count": 0, "bytes": 0, "today": 0, "latest": None}
        now = now or datetime.now(timezone.utc)
        midnight = utc_string(now.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0))
        with self.connect() as db:
            row = db.execute("""SELECT COUNT(*) AS count, COALESCE(SUM(bytes),0) AS bytes,
                COALESCE(SUM(received_at >= ?),0) AS today, MAX(received_at) AS latest FROM captures""",
                             (midnight,)).fetchone()
            return dict(row)


def maintain_archive(stop_event):
    """Run at startup and hourly even with no captures or connected clients."""
    while not stop_event.is_set():
        try:
            WeatherFaxStore.current().prune(archive_limits(Config.get()))
        except Exception:
            logger.exception("Weather fax archive retention failed")
        stop_event.wait(3600)
