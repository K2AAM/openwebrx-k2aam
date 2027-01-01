import threading
import os
from logging import Logger, Handler, LogRecord, Formatter


class LogPipe(threading.Thread):

    def __init__(self, level: int, logger: Logger, prefix: str = ""):
        threading.Thread.__init__(self)
        self.daemon = False
        self.level = level
        self.logger = logger
        self.prefix = prefix
        self.fdRead, self.fdWrite = os.pipe()
        # External decoders sometimes mix legacy bytes into UTF-8 output.
        # Keep draining their pipe even when a line contains malformed text.
        self.pipeReader = os.fdopen(self.fdRead, encoding="utf-8", errors="backslashreplace")
        self.start()

    def fileno(self):
        return self.fdWrite

    def run(self):
        with self.pipeReader:
            for line in self.pipeReader:
                self.logger.log(self.level, "{}: {}".format(self.prefix, line.strip('\n')))

    def close(self):
        os.close(self.fdWrite)


class HistoryHandler(Handler):
    handlers = {}

    @staticmethod
    def getHandler(name: str):
        if name not in HistoryHandler.handlers:
            HistoryHandler.handlers[name] = HistoryHandler()
        return HistoryHandler.handlers[name]

    def __init__(self, maxRecords: int = 200):
        super().__init__()
        self.history = []
        self.maxRecords = maxRecords
        self.setFormatter(Formatter(fmt="%(asctime)s - %(name)s - %(levelname)s - %(message)s"))

    def emit(self, record: LogRecord) -> None:
        self.history.append(record)
        # truncate
        self.history = self.history[-self.maxRecords:]

    def getFormattedHistory(self) -> str:
        return "\n".join([self.format(r) for r in self.history])


def profile_client(handshake):
    """A diagnostic hint only. Never trust client labels for authorization."""
    return {
        "openwebrx.js": "receiver-page",
        "k2aam-noise-logger": "noise-logger",
        "k2aam-compare": "radioops-compare",
        "k2aam-beacons": "radioops-beacons",
        "k2aam-receiver-lab": "receiver-lab",
    }.get(handshake.get("client"), "other")


def log_profile_request(logger, source, target, origin):
    """Log before switch so an ensuing teardown can be matched to its caller."""
    try:
        props = source.getProps()
        active = props["profile_id"] if "profile_id" in props else None
        if active == target:
            return
        profile = source.getProfiles()[target]
        logger.info("Profile request · origin=%s sdr=%r from=%r to=%r center_hz=%r sample_rate=%r",
                    origin, source.getId(), active, target, profile["center_freq"], profile["samp_rate"])
    except Exception:
        # A disappearing profile or incomplete source must not change tune behavior.
        logger.debug("Profile request metadata unavailable", exc_info=True)
