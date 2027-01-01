"""RadioOps archive, restricted agent and authenticated API tests (no SDR or SSH needed)."""
import base64
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.machinery import SourceFileLoader
from importlib.util import spec_from_loader, module_from_spec
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

FLEET_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FLEET_DIR))
from fax_archive import FaxArchive, PAGE
import fleet

loader = SourceFileLoader("radioops_agent_under_test", str(FLEET_DIR / "k2aam-fleet-agent"))
agent = module_from_spec(spec_from_loader(loader.name, loader))
loader.exec_module(agent)

NOW = 1798452000
PNG = b"\x89PNG\r\n\x1a\n" + b"fixture" * 20
BMP = b"BM" + b"fixture" * 20
A = {"name": "websdrv2", "host": "local"}
B = {"name": "optiplexsdr", "host": "other"}


def metadata(number, when=NOW, image=PNG, **extra):
    stamp = datetime.fromtimestamp(when, timezone.utc).isoformat(timespec="seconds")
    return dict(id=f"{number:032x}", received_at=stamp, finished_at=stamp, frequency_hz=6338600,
                station_hint="NMF", source="scheduled", receiver="K2AAM", sdr="RSPdx-R2", profile="HF",
                antenna="C", ioc=576, lpm=120, width=1812, height=1200, depth=8,
                completion="end_marker", format="png" if image == PNG else "bmp", bytes=len(image)) | extra


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.now = NOW
        self.ask = Mock()
        self.store = FaxArchive(self.temp.name, self.ask, clock=lambda: self.now)

    def test_durable_exact_metadata_and_image(self):
        row = metadata(1)
        self.assertTrue(self.store.save(A["name"], row, PNG))
        self.assertFalse(self.store.save(A["name"], row, PNG))
        reopened = FaxArchive(self.temp.name, self.ask, clock=lambda: self.now)
        item, = reopened.list()["captures"]
        self.assertEqual(item["remote_id"], row["id"])
        self.assertEqual(item["frequency_hz"], 6338600)
        self.assertEqual(item["antenna"], "C")
        self.assertEqual(reopened.image(item["id"]), ("png", PNG))
        self.assertEqual(reopened.summary([A["name"]], True)["today"], 1)

    def test_separate_receivers_and_filters(self):
        self.store.save(A["name"], metadata(1), PNG)
        self.store.save(B["name"], metadata(1, image=BMP, station_hint=None, frequency_hz=9108100,
                                             source="continuous"), BMP)
        self.assertEqual(self.store.list()["total"], 2)
        self.assertEqual(self.store.list(name=A["name"], station="NMF", frequency=6338600, source="scheduled")["total"], 1)
        self.assertEqual(self.store.list(station="unknown")["total"], 1)
        self.assertEqual(len(self.store.list(limit=1, offset=1)["captures"]), 1)
        self.assertEqual(self.store.summary([A["name"]], True)["receivers"][0]["state"], "archived")

    def test_shared_stop_and_baseline_across_pages(self):
        for i, height in enumerate([1217, 1259, 1243, 1252, 1283, 1279, 1274, 1229]):
            self.store.save(A["name"], metadata(i, NOW-10000+i*1000, height=height, sdr="RSP", frequency_hz=4608100), PNG)
        for i, (site, sdr, freq, age) in enumerate([
                (A, "RSP", 4344100, 0), (B, "RSP", 7111000, 0), (A, "other", 3456000, 0),
                (A, "RSP", 1234000, 6), (A, "RSP", 4608100, 0)]):
            self.store.save(site["name"], metadata(20+i, NOW-337, sdr=sdr, frequency_hz=freq,
                            height=659, completion="interrupted", finished_at=metadata(0, NOW-age)["finished_at"]), PNG)
        item = self.store.list(name=A["name"], frequency=4608100, limit=1)["captures"][0]
        self.assertEqual(item["diagnostics"], dict(scan_seconds=329.5, elapsed=337, also_stopped=[4344100],
                         typical_rows=1255.5, typical_seconds=627.8, baseline_count=8, short=True))

    def test_variable_products_and_missing_timing(self):
        for i, height in enumerate([310, 1450, 610, 1300, 1150, 550]):
            self.store.save(A["name"], metadata(i, NOW-10+i, height=height, finished_at=None), PNG)
        d = self.store.list()["captures"][0]["diagnostics"]
        self.assertEqual(d, {"scan_seconds": 275})

    def test_retention_and_tombstones(self):
        self.store = FaxArchive(self.temp.name, self.ask, limits=(2, 10000, len(PNG)*2), clock=lambda: self.now)
        self.store.save(A["name"], metadata(1, NOW-10), PNG)
        first = self.store.list()["captures"][0]["id"]
        self.store.save(A["name"], metadata(2, NOW-5), PNG)
        self.store.save(A["name"], metadata(3), PNG)
        self.assertEqual(self.store.list()["total"], 2)
        self.assertIsNone(self.store.image(first))
        self.assertFalse(self.store.save(A["name"], metadata(1, NOW-10), PNG))
        self.now += 10001
        self.store.prune()
        self.assertEqual(self.store.list()["total"], 0)

    def test_size_retention_and_bad_data(self):
        self.store = FaxArchive(self.temp.name, self.ask, limits=(10, 10000, len(PNG)+10), clock=lambda: self.now)
        self.store.save(A["name"], metadata(1, NOW-10), PNG)
        self.store.save(A["name"], metadata(2), PNG)
        self.assertEqual(self.store.list()["total"], 1)
        for row, image in [(metadata(3, id="../x"), PNG), (metadata(3, bytes=1000), PNG),
                           (metadata(3), b"x"*len(PNG)), (metadata(3, received_at="no timestamp"), PNG)]:
            with self.assertRaises(ValueError):
                self.store.save(A["name"], row, image)
        self.assertIsNone(self.store.image("../radioops-faxes.sqlite3"))

    def fake_receiver(self, rows):
        def answer(r, word, timeout, **args):
            self.assertEqual(word, "fax")
            if args["kind"] == "status":
                return {"api_version": 1, "archive": {"count": len(rows)}, "active_decoders": []}, None
            if args["kind"] == "captures":
                off = args["offset"]
                return {"api_version": 1, "total": len(rows), "captures": rows[off:off+PAGE]}, None
            return {"image": base64.b64encode(PNG).decode()}, None
        self.ask.side_effect = answer

    def test_sync_is_bounded_resumes_and_never_uses_public_url(self):
        self.fake_receiver([metadata(i, NOW-i) for i in range(1, 13)])
        self.store.sync([dict(A, url="https://example.invalid/not-used")], {A["name"]})
        self.assertEqual(self.store.list()["total"], 8)
        self.store.sync([A], {A["name"]})
        self.assertEqual(self.store.list()["total"], 12)
        self.ask.reset_mock()
        self.store.sync([A], {A["name"]})
        self.assertFalse(any(c.kwargs.get("kind") == "image" for c in self.ask.call_args_list))
        self.assertEqual(self.store.summary([A["name"]], True)["receivers"][0]["state"], "ready")

    def test_backfill_walks_past_first_page(self):
        rows = [metadata(i, NOW-i) for i in range(1, 104)]
        for row in rows[:PAGE]:
            self.store.save(A["name"], row, PNG)
        self.fake_receiver(rows)
        self.store.sync([A], {A["name"]})
        self.assertEqual(self.store.list()["total"], 103)

    def test_paused_offline_old_agent_and_bad_response(self):
        self.store.save(A["name"], metadata(1), PNG)
        self.store.sync([A], {A["name"]}, enabled=False)
        self.ask.assert_not_called()
        self.store.sync([A], set())
        self.ask.assert_not_called()
        self.assertEqual(self.store.summary([A["name"]], True)["receivers"][0]["state"], "offline")
        self.ask.return_value = (None, "unknown request")
        self.store.sync([A], {A["name"]})
        status, = self.store.summary([A["name"]], True)["receivers"]
        self.assertIn("Update this receiver", status["error"])
        self.assertEqual(self.store.list()["total"], 1)
        self.ask.return_value = (["bad"], None)
        self.store.sync([A], {A["name"]})
        self.assertEqual(self.store.summary([A["name"]], True)["receivers"][0]["state"], "unavailable")

    def test_authorized_routes_and_independent_archive_failure(self):
        self.store.save(A["name"], metadata(1), PNG)
        h = object.__new__(fleet.Handler)
        h.path = "/api/faxes?frequency_hz=6338600"
        h.who = Mock(return_value=None)
        h.send = Mock()
        with patch.object(fleet, "FAXES", self.store, create=True), patch.object(self.store, "list", wraps=self.store.list) as listing:
            h.do_GET()
            listing.assert_not_called()
            h.who.return_value = "owner"
            h.do_GET()
            item = h.send.call_args.args[1]["captures"][0]
            h.path = item["image_path"]
            h.do_GET()
            self.assertEqual(h.send.call_args.args, (200, PNG, "image/png"))
            h.path = "/api/faxes/image/../etc/passwd"
            h.do_GET()
            self.assertEqual(h.send.call_args.args[0], 404)
            h.path = "/api/faxes?limit=10000"
            h.do_GET()
            self.assertEqual(h.send.call_args.args[0], 400)
        h.path = "/api/operations"
        with patch.object(fleet, "FAXES", None, create=True), patch.object(fleet, "HISTORY", Mock(), create=True):
            h.do_GET()
            self.assertEqual(h.send.call_args.args[0], 200)
            self.assertEqual(h.send.call_args.args[1]["faxes"], {"error": "Archive unavailable"})


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.requests = []
        requests = self.requests
        class Local(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_GET(self):
                requests.append(self.path)
                if self.path == "/api/weatherfax/v1/status":
                    data, kind, status = b'{"api_version":1}', "application/json", 200
                elif self.path == "/api/weatherfax/v1/captures?limit=100&offset=100":
                    data, kind, status = b'{"api_version":1,"total":0,"captures":[]}', "application/json", 200
                elif self.path == "/api/weatherfax/v1/image/" + "1"*32:
                    data, kind, status = PNG, "image/png", 200
                else:
                    data, kind, status = b"", "text/html", 302
                self.send_response(status)
                self.send_header("Content-Type", kind)
                if status == 302:
                    self.send_header("Location", "/private")
                self.end_headers()
                self.wfile.write(data)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Local)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = patch.object(agent, "port", return_value=self.server.server_port)
        self.port.start()
        self.addCleanup(self.port.stop)

    def test_fixed_local_api_paths_and_image(self):
        self.assertEqual(agent.fax({"kind": "status"}), {"api_version": 1})
        self.assertEqual(agent.fax({"kind": "captures", "offset": 100})["total"], 0)
        self.assertEqual(base64.b64decode(agent.fax({"kind": "image", "id": "1"*32})["image"]), PNG)
        self.assertEqual(len(self.requests), 3)

    def test_rejects_path_injection_and_never_follows_redirect(self):
        for args in ({"kind": "image", "id": "../private"}, {"kind": "status/../../private"},
                     {"kind": "captures", "offset": "0&foo=bar"}, {"kind": "captures", "offset": -1}):
            self.assertIn("error", agent.fax(args))
        self.assertEqual(self.requests, [])
        self.assertIn("error", agent.fax({"kind": "image", "id": "2"*32}))
        self.assertNotIn("/private", self.requests)


if __name__ == "__main__":
    unittest.main()
