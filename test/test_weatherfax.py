from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from owrx.config.defaults import defaultConfig
from owrx.controllers.weatherfax import WeatherFaxApiController, WeatherFaxController, status_data, query_filters
from owrx.faxschedule import STATIONS, broadcast_status, scheduled_frequencies, station_windows
from owrx.weatherfax import WeatherFaxStore, utc_string, station_hint, source_context


NOW = datetime(2026, 12, 28, 2, 30, tzinfo=timezone.utc)
LIMITS = (1000, 90, 512)


class WeatherFaxStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = WeatherFaxStore(self.root)
        self.path = self.root / "page.bmp"
        self.path.write_bytes(b"BM" + b"\0" * 100)

    def capture(self, when=NOW, frequency=6338600, limits=LIMITS, source="scheduled", **extra):
        values = dict(received_at=utc_string(when), frequency_hz=frequency,
                      station_hint=station_hint(frequency), source=source, receiver="<K2AAM>",
                      sdr="RSPdx-R2", profile="HF", antenna="C", ioc=576, lpm=120,
                      width=1812, height=800, depth=8, completion="end_marker")
        values.update(extra)
        return self.store.save(self.path, values, limits, now=NOW)

    def test_empty_archive_does_not_create_database(self):
        self.assertEqual(self.store.list()["total"], 0)
        self.assertIsNone(self.store.image("missing"))
        self.assertEqual(self.store.stats(NOW)["count"], 0)
        self.store.prune(LIMITS, NOW)
        self.assertFalse(self.store.path.exists())

    def test_exact_metadata_and_persistent_image(self):
        identifier = self.capture()
        reopened = WeatherFaxStore(self.root)
        item, = reopened.list()["captures"]
        self.assertEqual(item["id"], identifier)
        self.assertEqual(item["frequency_hz"], 6338600)
        self.assertEqual(item["station_hint"], "NMF")
        self.assertEqual(item["antenna"], "C")
        self.assertEqual(item["received_at"], "2026-12-28T02:30:00+00:00")
        self.assertEqual(reopened.image(identifier), ("bmp", self.path.read_bytes()))
        self.assertEqual(reopened.stats(NOW)["today"], 1)

    def test_count_age_and_size_retention_independent_of_legacy(self):
        old = self.capture(NOW - timedelta(days=7))
        first = self.capture(NOW - timedelta(hours=2))
        latest = self.capture(NOW - timedelta(hours=1))
        other = self.root / "FAX-other.png"
        other.write_bytes(b"legacy")
        self.store.prune((2, 2, 16), NOW)
        self.assertIsNone(self.store.image(old))
        self.assertIsNotNone(self.store.image(first))
        self.path.write_bytes(b"BM" + b"x" * (9 * 1024 * 1024))
        new = self.capture(limits=(3, 90, 16))
        self.assertEqual(self.store.list()["total"], 3)
        self.capture(NOW + timedelta(seconds=1), limits=(3, 90, 16))
        self.assertIsNone(self.store.image(new))
        self.assertIsNone(self.store.image(latest))
        self.assertEqual(self.store.list()["total"], 1)
        self.assertEqual(other.read_bytes(), b"legacy")

    def test_age_without_new_capture(self):
        self.capture(NOW - timedelta(days=4))
        self.store.prune((100, 2, 16), NOW)
        self.assertEqual(self.store.stats(NOW)["count"], 0)

    def test_filters_pagination_and_concurrent_saves(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            ids = list(pool.map(lambda n: self.capture(NOW-timedelta(seconds=n), 6338600 if n%2 else 8502000), range(12)))
        self.assertEqual(len(set(ids)), 12)
        page = self.store.list(limit=2, offset=2, station="NMF", source="scheduled")
        self.assertEqual(page["total"], 6)
        self.assertEqual(len(page["captures"]), 2)
        self.assertEqual(self.store.list(frequency=8502000)["total"], 6)
        self.capture(frequency=1234567, source="interactive")
        self.assertEqual(self.store.list(station="unknown")["total"], 1)
        self.assertEqual(self.store.list(source="interactive")["total"], 1)

    def test_rejected_oversize_does_not_replace_previous(self):
        saved = self.capture()
        with self.path.open("wb") as f:
            f.truncate(17 * 1024 * 1024)
        with self.assertRaises(ValueError):
            self.capture(limits=(100, 90, 16))
        self.assertIsNotNone(self.store.image(saved))

    def test_api_and_escaped_gallery(self):
        identifier = self.capture()
        request = SimpleNamespace(query={}, matches=Mock())
        request.matches.group.return_value = identifier
        api = WeatherFaxApiController(Mock(), request, {})
        api.send_response = Mock()
        with patch.object(WeatherFaxStore, "current", return_value=self.store):
            api.indexAction()
            data = json.loads(api.send_response.call_args.args[0])
            self.assertEqual(data["captures"][0]["image_path"], "/api/weatherfax/v1/image/" + identifier)
            self.assertNotIn("image", data["captures"][0])
            api.image()
            self.assertEqual(api.send_response.call_args.kwargs["content_type"], "image/bmp")
            request.matches.group.return_value = "../weatherfax.sqlite3"
            api.image()
            self.assertEqual(api.send_response.call_args.kwargs["code"], 404)
            request.query = {"limit": ["10000"]}
            api.indexAction()
            self.assertEqual(api.send_response.call_args.kwargs["code"], 400)
            request.query = {}
            gallery = WeatherFaxController(Mock(), request, {})
            gallery.template_variables = Mock(return_value={"header": ""})
            gallery.send_response = Mock()
            gallery.indexAction()
            html = gallery.send_response.call_args.args[0]
            self.assertIn("&lt;K2AAM&gt;", html)
            self.assertNotIn("<K2AAM>", html)
            self.assertIn("6338.6 kHz", html)

    def test_status_matches_scheduler_and_no_hardware_claim(self):
        config = dict(defaultConfig.items())
        config.update(fax_schedule_enabled=True, services_enabled=True,
                      services_decoders=["fax"], fax_schedule_allowlist="6338.6",
                      fax_schedule_custom="6338.6 2350-0030")
        active = [{"mode": "fax", "freq": 6338600, "sdr": "RSPdx-R2", "band": "HF", "scheduled": True},
                  {"mode": "ft8", "freq": 7074000, "sdr": "SDR", "band": "HF", "scheduled": False}]
        data = status_data(self.store, config, active, NOW)
        self.assertEqual(len(data["active_decoders"]), 1)
        self.assertEqual(data["archive"]["count"], 0)
        self.assertEqual({freq for window in data["windows"] if window["active"] for freq in window["frequencies_hz"]},
                         scheduled_frequencies(config, NOW, (0, 30_000_000), 150, 2750))
        overnight = broadcast_status(config, NOW.replace(hour=0, minute=15))
        self.assertTrue(any(w["active"] and w["station"] is None for w in overnight))

    def test_all_station_presets_archive_and_schedule_status(self):
        config = dict(defaultConfig.items())
        config.update(fax_schedule_enabled=True, fax_schedule_stations=list(STATIONS))
        for code in STATIONS:
            with self.subTest(station=code):
                self.assertEqual(query_filters({"station": [code]})["station"], code)
                for window in station_windows([code]):
                    self.assertEqual(station_hint(window.frequency), code)
                self.capture(frequency=station_windows([code])[0].frequency)
                self.assertEqual(self.store.list(station=code)["total"], 1)
        with self.assertRaises(ValueError):
            query_filters({"station": ["not-a-station"]})
        for hour in (0, 4, 10, 18, 23):
            now = NOW.replace(hour=hour)
            windows = broadcast_status(config, now)
            self.assertEqual(
                {f for w in windows if w["active"] for f in w["frequencies_hz"]},
                scheduled_frequencies(config, now, (0, 30_000_000), 150, 2750),
            )

    def test_context_public_fields_only(self):
        source = Mock()
        source.getName.return_value = "RSPdx"
        source.getProfileName.return_value = "HF"
        source.getProps.return_value = {"antenna": "C", "device": "private"}
        self.assertEqual(source_context(source), dict(sdr="RSPdx", profile="HF", antenna="C"))
        self.assertIsNone(station_hint(6340500))


if __name__ == "__main__":
    unittest.main()
