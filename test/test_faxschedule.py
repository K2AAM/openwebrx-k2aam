"""Weather fax station presets, window math and independent decoder lifecycle."""

from datetime import datetime, timezone, timedelta
from unittest import TestCase, main
from unittest.mock import Mock

from owrx.faxschedule import (
    ScheduledFaxServices, FaxWindow, parse_custom_windows, parse_time,
    scheduled_frequencies, station_windows,
)
from owrx.config.defaults import defaultConfig


class FaxScheduleTests(TestCase):
    def setUp(self):
        self.config = {
            **{name: defaultConfig[name] for name in (
                "fax_schedule_stations", "fax_schedule_custom", "fax_schedule_allowlist",
                "fax_schedule_lead", "fax_schedule_tail",
            )},
            "fax_schedule_enabled": True,
        }

    def active(self, hour, minute, sec=0, rf=(0, 30_000_000), continuous=()):
        now = datetime(2026, 12, 27, hour, minute, sec, tzinfo=timezone.utc)
        return scheduled_frequencies(self.config, now, rf, 150, 2750, continuous)

    def test_station_frequencies_apply_noaa_usb_offset(self):
        # NOAA published assigned frequencies (Hz). Keep the independent
        # reference values here because Debian pybuild runs discovery from a
        # staging tree which does not include the source-only bookmarks.d.
        assigned = {
            "NMF": (4235000, 6340500, 9110000, 12750000),
            "NMG": (4317900, 8503900, 12789900, 17146400),
            "NMC": (4346000, 8682000, 12786000, 17151200, 22527000),
            "NOJ": (2054000, 4298000, 8459000, 12412500),
            "KVM70": (9982500, 11090000, 16135000),
            "DWD": (3855000, 7880000, 13882500),
            "GYA": (2618500, 4610000, 8040000, 11086500),
        }
        for station, frequencies in assigned.items():
            with self.subTest(station=station):
                expected = {frequency - 1900 for frequency in frequencies}
                self.assertEqual({w.frequency for w in station_windows([station])}, expected)

    def test_default_preselected_boston_not_enabled_automatically(self):
        self.assertFalse(defaultConfig["fax_schedule_enabled"])
        self.assertEqual(defaultConfig["fax_schedule_stations"], ["NMF"])
        self.config["fax_schedule_enabled"] = False
        self.assertEqual(self.active(3, 0), set())

    def test_nmf_first_session_guard_and_end(self):
        morning = {4233100, 6338600, 9108100}
        self.assertEqual(self.active(2, 27, 59), set())
        self.assertEqual(self.active(2, 28), morning)
        self.assertEqual(self.active(4, 52), morning)  # last chart starts now
        self.assertEqual(self.active(5, 11, 59), morning)
        self.assertEqual(self.active(5, 12), set())

    def test_nmf_second_and_day_sessions(self):
        self.assertEqual(self.active(8, 0), {4233100, 6338600, 9108100})
        self.assertEqual(self.active(14, 0), {6338600, 9108100, 12748100})
        self.assertEqual(self.active(16, 20), set())
        self.assertEqual(self.active(18, 58), {6338600, 9108100, 12748100})
        self.assertEqual(self.active(22, 58), {6338600, 9108100, 12748100})
        self.assertEqual(self.active(22, 59), set())

    def test_new_orleans_midnight_and_day_frequency(self):
        self.config["fax_schedule_stations"] = ["NMG"]
        base = {4316000, 8502000, 12788000}
        self.assertEqual(self.active(23, 57, 59), set())
        self.assertEqual(self.active(23, 58), base)
        self.assertEqual(self.active(0, 0), base)
        self.assertEqual(self.active(3, 4), base)
        self.assertEqual(self.active(3, 5), set())
        self.assertEqual(self.active(12, 0), base | {17144500})
        self.assertEqual(self.active(18, 0), base | {17144500})

    def test_point_reyes_frequency_slots(self):
        self.config["fax_schedule_stations"] = ["NMC"]
        base = {8680100, 12784100, 17149300}
        self.assertEqual(self.active(1, 38), base | {4344100})
        self.assertEqual(self.active(14, 0), base | {4344100})
        self.assertEqual(self.active(16, 28), set())
        self.assertEqual(self.active(18, 20), base)
        self.assertEqual(self.active(18, 38), base | {22525100})
        self.assertEqual(self.active(0, 15), base | {22525100})
        self.assertEqual(self.active(0, 16), set())

    def test_kodiak_and_honolulu_cross_midnight(self):
        self.config["fax_schedule_stations"] = ["NOJ"]
        all_channels = {2052100, 4296100, 8457100, 12410600}
        self.assertEqual(self.active(23, 0), all_channels)
        self.assertEqual(self.active(0, 37), all_channels)
        self.assertEqual(self.active(0, 38), set())
        self.assertEqual(self.active(12, 19), set())
        self.config["fax_schedule_stations"] = ["KVM70"]
        self.assertEqual(self.active(5, 19), {9980600, 11088100})
        self.assertEqual(self.active(17, 19), {11088100, 16133100})
        self.assertEqual(self.active(0, 0), {11088100, 16133100})
        self.assertEqual(self.active(4, 16), set())

    def test_transatlantic_stations_and_allowlist(self):
        self.config["fax_schedule_stations"] = ["DWD", "GYA"]
        dwd = {3853100, 7878100, 13880600}
        gya = {4608100, 8038100}
        self.assertEqual(self.active(2, 0), gya | {2616600})
        self.assertEqual(self.active(4, 30), dwd | gya | {2616600})
        self.assertEqual(self.active(10, 0), dwd | gya | {11084600})
        self.assertEqual(self.active(12, 15), gya | {11084600})
        self.assertEqual(self.active(23, 0), gya | {2616600})
        self.config["fax_schedule_allowlist"] = "7878.1, 8038.1"
        self.assertEqual(self.active(10, 0, rf=(7800000, 8000000)), {7878100})

    def test_custom_windows_include_midnight_and_single_chart(self):
        self.config["fax_schedule_stations"] = []
        self.config["fax_schedule_custom"] = "6338.6 2350-0030; 9108.1 1500-1500"
        self.assertEqual(self.active(23, 47, 59), set())
        self.assertEqual(self.active(23, 48), {6338600})
        self.assertEqual(self.active(0, 49, 59), {6338600})
        self.assertEqual(self.active(0, 50), set())
        self.assertEqual(self.active(15, 0), {9108100})
        self.assertEqual(self.active(15, 20), set())

    def test_full_usb_passband_allowlist_and_continuous_dedupe(self):
        self.config["fax_schedule_allowlist"] = "6338.6, 9108.1"
        self.assertEqual(self.active(3, 0, rf=(6000000, 7000000)), {6338600})
        self.assertEqual(self.active(3, 0, rf=(6338000, 6340000)), set())
        self.assertEqual(self.active(3, 0, continuous={6338600}), {9108100})
        self.assertEqual(self.active(3, 0, rf=(7000000, 8000000)), set())

    def test_overlapping_station_and_custom_windows_are_deduped(self):
        self.config["fax_schedule_custom"] = "6338.6 0200-0600; 6338.6 0300-0900"
        self.config["fax_schedule_allowlist"] = "6338.6"
        self.assertEqual(self.active(3, 0), {6338600})
        self.assertEqual(self.active(6, 30), {6338600})

    def test_timezone_conversion_and_naive_rejection(self):
        now = datetime(2026, 3, 8, 22, 0, tzinfo=timezone(timedelta(hours=-5)))
        # 03:00 UTC on the following calendar day
        result = scheduled_frequencies(self.config, now, (0, 30_000_000), 150, 2750)
        self.assertEqual(result, {4233100, 6338600, 9108100})
        with self.assertRaises(ValueError):
            scheduled_frequencies(self.config, now.replace(tzinfo=None), (0, 30_000_000), 150, 2750)

    def test_invalid_custom_and_bounds(self):
        for value in ("6338.6 2400-0030", "6338.6 0060-0100", "hello",
                      "6338.6 9:00-1000", "0 0300-0400", "6310,6311 0200-0400"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_custom_windows(value)
        self.config["fax_schedule_lead"] = -1
        with self.assertRaises(ValueError):
            self.active(3, 0)

    def test_very_long_custom_window_padding_covers_full_day(self):
        window = FaxWindow(6338600, parse_time("0000"), parse_time("2359"))
        self.assertTrue(window.contains(0, 2, 20))
        self.assertTrue(window.contains(86399, 2, 20))


class FaxReconcileTests(TestCase):
    def test_only_changed_scheduled_channels_are_started_or_stopped(self):
        first, second, third = Mock(), Mock(), Mock()
        start = Mock(side_effect=[first, second, third])
        schedule = ScheduledFaxServices(start)
        schedule.reconcile({100, 200})
        schedule.reconcile({100, 200})
        self.assertEqual(start.call_count, 2)
        schedule.reconcile({200, 300})
        first.stop.assert_called_once()
        second.stop.assert_not_called()
        self.assertEqual(start.call_count, 3)
        schedule.reconcile(set())
        second.stop.assert_called_once()
        third.stop.assert_called_once()
        self.assertFalse(schedule.services)

    def test_failed_channel_retries_without_restarting_good_channel(self):
        good, recovered = Mock(), Mock()
        start = Mock(side_effect=[OSError("temporary failure"), good, recovered])
        schedule = ScheduledFaxServices(start)
        with self.assertLogs("owrx.faxschedule", level="ERROR"):
            schedule.reconcile({100, 200})
        self.assertEqual(set(schedule.services), {200})
        schedule.reconcile({100, 200})
        self.assertEqual(set(schedule.services), {100, 200})
        good.stop.assert_not_called()

    def test_schedule_allowlist_live_change_and_clear(self):
        first, second = Mock(), Mock()
        start = Mock(side_effect=[first, second])
        schedule = ScheduledFaxServices(start)
        schedule.reconcile({6338600})
        schedule.reconcile({9108100})
        first.stop.assert_called_once()
        schedule.reconcile(set())
        second.stop.assert_called_once()


if __name__ == "__main__":
    main()
