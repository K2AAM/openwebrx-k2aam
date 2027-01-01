from owrx.storage import Storage
from owrx.faxarchive import FaxArchive
from owrx.weatherfax import station_hint, utc_string
from owrx.config import Config
from csdr.module import ThreadModule
from pycsdr.types import Format
from datetime import datetime, timezone
from threading import RLock
import base64
import pickle
import struct
import logging

from owrx import faxpriority

logger = logging.getLogger(__name__)


class FaxParser(ThreadModule):
    """Parse the top-down BMP stream emitted by CSDR's FaxDecoder."""

    def __init__(self, service: bool = False):
        self.service = service
        self.capture_source = "continuous" if service else "interactive"
        self.receiver = self.priority_token = None
        self.capture_context = lambda: {}
        self.frequency = 0
        self.data = bytearray()
        self.width = self.height = self.depth = self.line = 0
        self.archive = None
        self.frame_lock = RLock()
        super().__init__()

    def getInputFormat(self) -> Format:
        return Format.CHAR

    def getOutputFormat(self) -> Format:
        return Format.CHAR

    def myName(self) -> str:
        return "%s%s" % (
            "Service" if self.service else "Client",
            " at %dkHz" % (self.frequency // 1000) if self.frequency > 0 else ""
        )

    def setDialFrequency(self, frequency: int) -> None:
        with self.frame_lock:
            if frequency != self.frequency:
                # Finish the part received at the old frequency. Do not save
                # remaining rows of that page under the new frequency.
                self.finishArchive("retuned")
                self.frequency = frequency

    def setCaptureContext(self, source, context, receiver=None):
        self.receiver = receiver
        self.capture_source = source
        self.capture_context = context

    def finishArchive(self, completion="interrupted"):
        if self.priority_token is not None:
            faxpriority.finish(self.receiver, self.priority_token)
            self.priority_token = None

        archive, self.archive = self.archive, None
        if archive is not None:
            try:
                archive.finish(self.line, Config.get()["fax_min_length"], completion)
            except Exception:
                logger.exception("%s: failed to finalize fax image", self.myName())

    def finishFrame(self, completion="interrupted"):
        self.finishArchive(completion)
        self.width = self.height = self.depth = self.line = 0

    def run(self):
        logger.debug("%s starting...", self.myName())
        try:
            while self.doRun:
                reader = self.reader
                if reader is None:
                    break
                inp = reader.read()
                if inp is None:
                    break
                self.data.extend(inp.tobytes())
                while self.doRun:
                    out = self.process()
                    if out is None:
                        break
                    writer = self.writer
                    if out and writer is not None:
                        writer.write(pickle.dumps(out))
        except (BrokenPipeError, ValueError):
            if self.doRun:
                logger.exception("%s: fax stream interrupted", self.myName())
        finally:
            with self.frame_lock:
                self.finishFrame()
            self.doRun = False
            logger.debug("%s exiting...", self.myName())

    @staticmethod
    def parseHeader(data):
        """Validate CSDR's 54-byte header; return dimensions and palette size."""
        if len(data) < 54 or data[:2] != b"BM" or data[6] not in (72, 144):
            return None
        offset, dib, width, height, planes, depth, compression = struct.unpack_from("<IIiiHHI", data, 10)
        header_size = 54 + (1024 if depth == 8 else 0)
        if (dib != 40 or planes != 1 or compression != 0 or depth not in (8, 24)
                or offset != header_size or not 12 <= width <= 4096 or width % 4
                or not -10000 <= height < 0):
            return None
        return width, -height, depth, header_size

    def beginFrame(self, header):
        self.width, self.height, self.depth, header_size = header
        self.line = 0
        ioc, lpm = self.data[6] * 4, self.data[7]
        if self.service and self.receiver is not None:
            self.priority_token = faxpriority.begin(self.receiver)
        filename = Storage.makeFileName("FAX-{0}", self.frequency)
        if self.service or Config.get()["fax_save_interactive"]:
            try:
                config = Config.get()
                metadata = {
                    "received_at": utc_string(datetime.now(timezone.utc)),
                    "frequency_hz": self.frequency,
                    "station_hint": station_hint(self.frequency),
                    "source": self.capture_source, "receiver": config["receiver_name"] if "receiver_name" in config else None,
                    "ioc": ioc, "lpm": lpm, "width": self.width, "depth": self.depth,
                }
                try:
                    metadata.update(self.capture_context())
                except Exception:
                    logger.debug("Fax capture context unavailable", exc_info=True)
                self.archive = FaxArchive(filename, self.data[:header_size], metadata)
            except Exception:
                logger.exception("%s: failed to open fax archive", self.myName())
        del self.data[:header_size]
        if self.service:
            return {}
        return {
            "mode": "Fax",
            "width": self.width,
            "height": self.height,
            "depth": self.depth,
            "faxMode": "IOC-%d %dLPM" % (ioc, lpm),
            "timestamp": datetime.now(timezone.utc).strftime("%H:%M:%S"),
            "filename": filename,
            "frequency": self.frequency,
        }

    def process(self):
        with self.frame_lock:
            return self._process()

    def _process(self):
        if self.width:
            # Scanlines from CSDR are 4-byte aligned; color is 3 bytes/pixel.
            row_size = self.width * (self.depth // 8)
            # A new valid BMP header at a row boundary can replace a page that
            # was interrupted without an end marker.
            if self.data.startswith(b"BM"):
                if len(self.data) < 54:
                    return None
                if self.parseHeader(self.data) is not None:
                    out = self.endMessage()
                    self.finishFrame("new_header")
                    return out
            if len(self.data) < row_size:
                return None
            row = self.data[:row_size]
            del self.data[:row_size]
            if row.startswith(b"END-PAGE!"):
                out = self.endMessage()
                self.finishFrame("end_marker")
                return out
            if self.archive is not None:
                try:
                    self.archive.write(row)
                except Exception:
                    logger.exception("%s: failed to write fax row", self.myName())
                    archive, self.archive = self.archive, None
                    try:
                        archive.discard()
                    except Exception:
                        logger.exception("Failed to discard incomplete fax")
            out = {} if self.service else {
                "mode": "Fax", "line": self.line, "width": self.width,
                "height": self.height, "depth": self.depth, "rle": False,
                "ended": False, "pixels": base64.b64encode(row).decode(),
            }
            self.line += 1
            if self.priority_token is not None:
                faxpriority.progress(self.receiver, self.priority_token)
            if self.line >= self.height:
                self.finishFrame("length_limit")
            return out

        # Idle: synchronize on a BMP header or a bracketed decoder message.
        # CSDR may emit additional END-PAGE! padding rows after the first one.
        while self.data:
            ph, pc = self.data.find(b"BM"), self.data.find(b" [")
            if pc >= 0 and (ph < 0 or pc < ph):
                del self.data[:pc]
                end = self.data.find(b"]")
                if end < 0:
                    # CSDR debug messages are <= 256 bytes. Recover from
                    # malformed messages instead of retaining unbounded data.
                    if len(self.data) > 256:
                        del self.data[:2]
                        continue
                    return None
                msg = self.data[2:end].decode(errors="replace")
                del self.data[:end + 1]
                logger.debug("%s says [%s]", self.myName(), msg)
                return {} if self.service else {
                    "mode": "Fax", "message": msg, "frequency": self.frequency
                }
            if ph >= 0:
                del self.data[:ph]
                if len(self.data) < 54:
                    return None
                header = self.parseHeader(self.data)
                if header is None:
                    del self.data[:2]
                    continue
                if len(self.data) < header[3]:
                    return None
                return self.beginFrame(header)
            # Preserve a possible split marker across input buffers.
            del self.data[:-1]
            return None
        return None

    def endMessage(self):
        return {} if self.service else {
            "mode": "Fax", "line": self.line, "width": self.width,
            "height": self.height, "depth": self.depth, "ended": True,
        }
