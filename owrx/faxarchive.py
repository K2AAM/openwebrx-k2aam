"""Stage weather fax pages until they are complete enough to publish."""

import logging
import os
import struct
import tempfile

from owrx.storage import Storage
from owrx.config.core import CoreConfig
from owrx.config import Config
from owrx.weatherfax import WeatherFaxStore, archive_limits

logger = logging.getLogger(__name__)


class FaxArchive:
    def __init__(self, filename, header, metadata=None):
        # Keep incomplete pages out of the Files gallery and its retention sweep.
        self.filename = filename
        self.metadata = metadata
        self.staging = tempfile.TemporaryDirectory(
            prefix=".fax-", dir=os.path.abspath(CoreConfig().get_temporary_directory())
        )
        self.path = os.path.join(self.staging.name, "page.bmp")
        try:
            self.file = open(self.path, "wb")
            self.file.write(header)
            self.header_size = len(header)
        except Exception:
            self.discard()
            raise

    def write(self, row):
        self.file.write(row)

    def discard(self):
        try:
            if hasattr(self, "file"):
                self.file.close()
        finally:
            self.staging.cleanup()

    def finish(self, lines, min_lines, completion="interrupted"):
        try:
            if lines < min_lines:
                return
            # The decoder's header advertises the maximum page length. Stop
            # markers are not pixels; adjust all BMP length fields to real rows.
            size = self.file.tell()
            for offset, value in ((2, size), (22, -lines), (34, size - self.header_size)):
                self.file.seek(offset)
                self.file.write(struct.pack("<i", value))
            self.file.close()

            # ImageMagick may not be installed or conversion may fail. The
            # original, correctly sized BMP remains a valid gallery image.
            Storage.convertImage(self.path, timeout=60)
            if os.path.isfile(self.path):
                image, ext = self.path, ".bmp"
            else:
                image, ext = self.path[:-4] + ".png", ".png"
            # Preserve the ordinary Files output even if persistent storage fails.
            config = Config.get()
            if self.metadata is not None and "fax_archive_enabled" in config and config["fax_archive_enabled"]:
                try:
                    capture_id = WeatherFaxStore.current().save(
                        image, dict(self.metadata, height=lines, completion=completion), archive_limits(config)
                    )
                    logger.info("Archived weather fax %s (%d lines, %s Hz, %s)", capture_id, lines,
                                self.metadata.get("frequency_hz"), completion)
                except Exception:
                    logger.exception("Persistent weather fax archive failed; keeping ordinary Files output")
            storage = Storage.getSharedInstance()
            published = storage.publishImage(image, self.filename + ext)
            logger.info("Saved fax image '%s' (%d lines)", published, lines)
            storage.cleanStoredFiles()
        finally:
            self.discard()
