"""Synthetic CSDR BMP stream tests (no SDR hardware or native decoder required)."""

import base64
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

from owrx.config import Config
from owrx.faxconfig import parse_fax_frequencies, add_fax_dials
from owrx.storage import Storage
from owrx.weatherfax import WeatherFaxStore
from owrx.property import PropertyLayer

# Use the real parser and ThreadModule, but stand in for the optional native
# bindings when running on a machine/CI without python3-csdr installed.
try:
    from owrx.fax import FaxParser
except ModuleNotFoundError as exc:
    if exc.name != "pycsdr":
        raise
    modules = types.ModuleType("pycsdr.modules")
    modules.Module = type("NativeModule", (), {})
    modules.Reader = modules.Writer = modules.Buffer = object
    formats = types.ModuleType("pycsdr.types")
    formats.Format = types.SimpleNamespace(CHAR=1)
    with patch.dict(sys.modules, {
        "pycsdr": types.ModuleType("pycsdr"),
        "pycsdr.modules": modules, "pycsdr.types": formats,
    }):
        from owrx.fax import FaxParser


def bmp_header(width=16, height=8, depth=8):
    palette = b"".join(bytes([i, i, i, 255]) for i in range(256)) if depth == 8 else b""
    size = width * height * (depth // 8)
    offset = 54 + len(palette)
    return (
        struct.pack("<2sI2B2xI", b"BM", offset + size, 144, 120, offset)
        + struct.pack("<IiiHHIIiiII", 40, width, -height, 1, depth, 0, size, 0, 0, 0, 0)
        + palette
    )


def feed(parser, data, chunk=137):
    messages = []
    for i in range(0, len(data), chunk):
        parser.data.extend(data[i:i + chunk])
        while True:
            out = parser.process()
            if out is None:
                break
            if out:
                messages.append(out)
    return messages


class FaxArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.config = {
            "fax_min_length": 2, "fax_save_interactive": False, "keep_files": 20,
            "image_compress": True, "image_compress_level": "7", "image_compress_filter": "5",
            "image_quantize": False, "image_quantize_colors": "256",
        }
        self.storage = Storage()
        self.patchers = [
            patch.object(Config, "get", return_value=self.config),
            patch("owrx.storage.CoreConfig"),
            patch("owrx.faxarchive.CoreConfig"),
            patch.object(Storage, "getSharedInstance", return_value=self.storage),
            patch.object(Storage, "makeFileName", side_effect=lambda pattern, frequency: pattern.format(
                "261227-120000" + ("-%d" % (frequency // 1000) if frequency else "")
            )),
        ]
        for p in self.patchers:
            m = p.start()
            self.addCleanup(p.stop)
            if p in self.patchers[1:3]:
                m.return_value.get_temporary_directory.return_value = str(self.directory)

    def files(self):
        return self.storage.getStoredFiles()

    def parser(self, service=True):
        p = FaxParser(service)
        p.setDialFrequency(6340500)
        self.addCleanup(p.finishFrame)
        return p

    def assert_bmp(self, name, width, lines, depth, rows):
        data = (self.directory / name).read_bytes()
        offset = struct.unpack_from("<I", data, 10)[0]
        self.assertEqual(struct.unpack_from("<ii", data, 18), (width, -lines))
        self.assertEqual(struct.unpack_from("<I", data, 2)[0], len(data))
        self.assertEqual(struct.unpack_from("<I", data, 34)[0], len(rows))
        self.assertEqual(struct.unpack_from("<H", data, 28)[0], depth)
        self.assertEqual(data[offset:], rows)

    def test_fax_priority_tracks_real_pages_only(self):
        from owrx import faxpriority as fp
        radio = types.SimpleNamespace()
        page = self.parser()
        page.setCaptureContext("scheduled", dict, radio)
        feed(page, bmp_header(height=1) + bytes(16))
        self.assertIsNone(fp.status(radio))
        self.config["fax_priority"] = True
        interactive = self.parser(False)
        interactive.setCaptureContext("interactive", dict, radio)
        feed(interactive, bmp_header())
        self.assertIsNone(fp.status(radio))
        feed(page, bmp_header() + bytes(16))
        self.assertEqual(fp.status(radio)["pages"], 1)
        self.assertIsNone(fp.status(types.SimpleNamespace()))
        feed(page, b"END-PAGE!" + bytes(7))
        self.assertIsNone(fp.status(radio))
        feed(page, bmp_header())
        page.setDialFrequency(4608100)
        self.assertIsNone(fp.status(radio))
        feed(page, bmp_header())
        page.finishFrame("interrupted")
        self.assertIsNone(fp.status(radio))
        feed(page, bmp_header(height=1) + bytes(16))
        self.assertIsNone(fp.status(radio))

    def test_priority_overlap_and_expiry(self):
        from owrx import faxpriority as fp
        self.config["fax_priority"] = True
        radio = types.SimpleNamespace()
        with patch.object(fp, "time") as clock:
            clock.monotonic.return_value = 0
            a = fp.begin(radio)
            clock.monotonic.return_value = 30
            b = fp.begin(radio)
            self.assertEqual(fp.status(radio), dict(pages=2, remaining=1170))
            fp.finish(radio, a)
            self.assertEqual(fp.status(radio)["pages"], 1)
            for now in range(60, 1201, 30):
                clock.monotonic.return_value = now
                fp.progress(radio, b)
            self.assertIsNone(fp.status(radio))
            fp.finish(radio, b)
            c = fp.begin(radio)
            clock.monotonic.return_value = 1246
            fp.progress(radio, c)
            self.assertIsNone(fp.status(radio))

    def test_partial_frame_header_fields_and_padding(self):
        p = self.parser()
        row = bytes(range(16))
        with patch.object(Storage, "convertImage"):
            self.assertEqual(feed(p, bmp_header() + row * 3, 1), [])
            self.assertEqual(self.files(), [])  # active page is invisible
            end = b"END-PAGE!" + b"\xff" * 7
            feed(p, end * 5, 3)
        self.assertEqual(len(self.files()), 1)
        self.assert_bmp(self.files()[0], 16, 3, 8, row * 3)
        self.assertFalse(list(self.directory.glob(".fax-*")))

    def test_interactive_default_and_opt_in_color(self):
        row = b"\x01\x02\x03" * 16
        p = self.parser(service=False)
        msgs = feed(p, bmp_header(height=2, depth=24) + row * 2, 7)
        self.assertEqual(msgs[0]["depth"], 24)
        self.assertEqual(base64.b64decode(msgs[1]["pixels"]), row)
        self.assertEqual(msgs[2]["line"], 1)
        self.assertEqual(self.files(), [])
        self.config["fax_save_interactive"] = True
        with patch.object(Storage, "convertImage"):
            feed(p, bmp_header(height=2, depth=24) + row * 2, 11)
        self.assert_bmp(self.files()[0], 16, 2, 24, row * 2)

    def test_short_page_discard_and_next_header(self):
        p = self.parser()
        row = b"\x10" * 16
        with patch.object(Storage, "convertImage"):
            feed(p, bmp_header() + row + b"END-PAGE!" + b"\xff" * 7)
            self.assertEqual(self.files(), [])
            feed(p, bmp_header(height=2) + row * 2)
        self.assertEqual(len(self.files()), 1)

    def test_new_header_finalizes_interrupted_frame(self):
        p = self.parser()
        row = b"\x10" * 16
        with patch.object(Storage, "convertImage"):
            feed(p, bmp_header() + row * 3 + bmp_header(height=2) + row * 2, 19)
        self.assertEqual(len(self.files()), 2)
        self.assert_bmp("FAX-261227-120000-6340.bmp", 16, 3, 8, row * 3)
        self.assert_bmp("FAX-261227-120000-6340-1.bmp", 16, 2, 8, row * 2)

    def test_retune_finishes_without_mixing_frequencies(self):
        p = self.parser()
        row = b"\x10" * 16
        with patch.object(Storage, "convertImage"):
            feed(p, bmp_header() + row * 3)
            p.setDialFrequency(9110000)
            feed(p, row * 5 + bmp_header(height=2) + row * 2)
        self.assert_bmp("FAX-261227-120000-6340.bmp", 16, 3, 8, row * 3)
        self.assert_bmp("FAX-261227-120000-9110.bmp", 16, 2, 8, row * 2)

    def test_shutdown_finalizes_and_short_frames_are_removed(self):
        p = self.parser()
        row = b"\x10" * 16
        with patch.object(Storage, "convertImage"):
            feed(p, bmp_header() + row * 3)
            p.run()  # no reader: same finalization path as EOF
        self.assert_bmp(self.files()[0], 16, 3, 8, row * 3)

    def test_gallery_retention_only_after_publication(self):
        self.config["keep_files"] = 1
        p = self.parser()
        row = b"\x10" * 16
        with patch.object(Storage, "convertImage"):
            feed(p, bmp_header(height=2) + row * 2)
            feed(p, bmp_header() + row)
            self.assertEqual(len(self.files()), 1)
            feed(p, row * 7)
        self.assertEqual(self.files(), ["FAX-261227-120000-6340-1.bmp"])

    def test_storage_failure_does_not_break_live_messages(self):
        self.config["fax_save_interactive"] = True
        p = self.parser(service=False)
        with patch("owrx.fax.FaxArchive", side_effect=OSError("disk full")):
            with self.assertLogs("owrx.fax", level="ERROR"):
                msgs = feed(p, bmp_header(height=2) + b"\x01" * 32)
        self.assertEqual(len(msgs), 3)
        self.assertEqual(self.files(), [])

    def test_persistent_archive_survives_ordinary_files_retention(self):
        self.config.update(fax_archive_enabled=True, fax_archive_max_files=10,
                           fax_archive_max_age_days=90, fax_archive_max_mib=16,
                           receiver_name="K2AAM", keep_files=1)
        store = WeatherFaxStore(self.directory)
        # The real runtime Config is a PropertyManager, not a dict.
        with patch.object(Config, "get", return_value=PropertyLayer(**self.config)), \
                patch.object(WeatherFaxStore, "current", return_value=store), \
                patch.object(Storage, "convertImage"):
            p = self.parser()
            p.setDialFrequency(6338600)
            p.setCaptureContext("scheduled", lambda: {"sdr": "RSPdx-R2", "profile": "HF", "antenna": "C"})
            feed(p, bmp_header(height=2) + b"\x01" * 32)
            p.setDialFrequency(9108100)
            feed(p, bmp_header() + b"\x01" * 48 + b"END-PAGE!" + b"\xff" * 7)
        self.assertEqual(len(self.files()), 1)
        self.assertEqual(store.list()["total"], 2)
        item, = store.list(frequency=6338600)["captures"]
        self.assertEqual((item["station_hint"], item["source"], item["antenna"], item["height"], item["completion"]),
                         ("NMF", "scheduled", "C", 2, "length_limit"))
        self.assertEqual(store.image(item["id"])[0], "bmp")

    def test_archive_failure_keeps_ordinary_files(self):
        self.config["fax_archive_enabled"] = True
        p = self.parser()
        with patch.object(WeatherFaxStore, "current", side_effect=OSError("disk full")), \
                patch.object(Storage, "convertImage"), self.assertLogs("owrx.faxarchive", level="ERROR"):
            feed(p, bmp_header(height=2) + b"\x01" * 32)
        self.assertEqual(len(self.files()), 1)

    def test_conversion_failure_keeps_bmp(self):
        with patch("owrx.storage.subprocess.check_call", side_effect=FileNotFoundError):
            feed(self.parser(), bmp_header(height=2) + b"\x01" * 32)
        self.assert_bmp(self.files()[0], 16, 2, 8, b"\x01" * 32)

    @unittest.skipUnless(shutil.which("convert") and shutil.which("identify"), "ImageMagick not installed")
    def test_real_png_conversion(self):
        p = self.parser()
        feed(p, bmp_header() + bytes(range(16)) * 3 + b"END-PAGE!" + b"\xff" * 7)
        name, = self.files()
        self.assertTrue(name.endswith(".png"))
        result = subprocess.check_output(["identify", "-format", "%wx%h", str(self.directory / name)])
        self.assertEqual(result, b"16x3")

    def test_debug_and_split_invalid_header(self):
        p = self.parser(service=False)
        msgs = feed(p, b"garbage [START]BM" + b"\x00" * 52 + bmp_header(height=2) + b"\x00" * 32, 1)
        self.assertEqual(msgs[0]["message"], "START")
        self.assertEqual(msgs[1]["height"], 2)
        self.assertEqual(len(msgs), 4)


class FaxFrequencyTests(unittest.TestCase):
    def test_parse_and_dedupe(self):
        self.assertEqual(parse_fax_frequencies(" 4235, 6340.5 9110 4235 "), [4235000, 6340500, 9110000])
        self.assertEqual(parse_fax_frequencies(""), [])

    def test_invalid_values(self):
        for value in ("nan", "inf", "abc", "30001", "-1", "0", "4235.0001", "1e99999999"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_fax_frequencies(value)

    def test_only_in_range_full_passband_and_no_duplicate(self):
        dials = [{"mode": "fax", "frequency": 4235000}, {"mode": "ft8", "frequency": 4250000}]
        self.assertEqual(add_fax_dials(dials, "4235, 4300, 4499, 6340.5", (4000000, 4500000), 150, 2750),
                         dials + [{"mode": "fax", "frequency": 4300000}])


if __name__ == "__main__":
    unittest.main()
