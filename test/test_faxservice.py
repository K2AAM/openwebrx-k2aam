"""Exercise real ServiceHandler scheduling with fake SDR/native dependencies.

This intentionally does not instantiate pycsdr or open hardware.
"""

from datetime import datetime, timezone
import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
from unittest import TestCase, main
from unittest.mock import Mock, patch

from owrx.config import Config
from owrx.config.defaults import defaultConfig
from owrx.property import PropertyLayer


def load_handler():
    """Import the service module with only hardware-dependent edges stubbed."""
    mode = lambda name: SimpleNamespace(
        modulation=name, get_bandpass=lambda: SimpleNamespace(low_cut=150, high_cut=2750),
        get_bandwidth=lambda: 5500,
    )
    modes = SimpleNamespace(
        getAvailableServices=lambda: [mode("fax"), mode("ft8")],
        findByModulation=mode,
    )

    class Chain:
        def __init__(self, mode, frequency):
            self.mode, self.frequency = mode, frequency
            self.stop = Mock()

        def getMode(self):
            return self.mode

        def getFrequency(self):
            return self.frequency

    source_state = SimpleNamespace(RUNNING="running", STOPPING="stopping")
    fake_modules = {
        "owrx.source": dict(SdrSourceEventClient=object, SdrSourceState=source_state, SdrClientClass=SimpleNamespace(INACTIVE=0)),
        "owrx.sdr": dict(SdrService=object),
        "owrx.bands": dict(Bandplan=SimpleNamespace(getSharedInstance=lambda: SimpleNamespace(
            collectDialFrequencies=lambda _: [{"mode": "ft8", "frequency": 7074000}]
        ))),
        "owrx.source.resampler": dict(Resampler=Mock()),
        "owrx.service.schedule": dict(ServiceScheduler=object),
        "owrx.service.chain": dict(ServiceDemodulatorChain=Chain),
        "owrx.modes": dict(Modes=modes, DigitalMode=object),
        "csdr.chain.demodulator": dict(BaseDemodulatorChain=object, ServiceDemodulator=object,
                                       DialFrequencyReceiver=object, FixedAudioRateChain=object),
        "pycsdr.modules": dict(Buffer=object),
    }
    stubs = {}
    for name, fields in fake_modules.items():
        stub = ModuleType(name)
        stub.__dict__.update(fields)
        stubs[name] = stub
    path = Path(__file__).resolve().parents[1] / "owrx/service/__init__.py"
    spec = importlib.util.spec_from_file_location("_weather_fax_service_under_test", path)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, stubs):
        spec.loader.exec_module(module)
    return module, Chain, source_state


class FakeTimer:
    def __init__(self, seconds, target, args=()):
        self.seconds, self.target, self.args = seconds, target, args
        self.cancelled = self.started = False

    def start(self):
        self.started = True

    def cancel(self):
        self.cancelled = True

    def fire(self):
        # Also allow firing a cancelled callback to simulate a stale timer race.
        self.target(*self.args)


class FaxServiceIntegrationTests(TestCase):
    def setUp(self):
        self.module, self.Chain, self.states = load_handler()
        self.props = PropertyLayer(center_freq=6700000, samp_rate=1500000, services=True)
        self.config = PropertyLayer(
            **{name: defaultConfig[name] for name in (
                "fax_service_frequencies", "fax_schedule_stations", "fax_schedule_custom",
                "fax_schedule_allowlist", "fax_schedule_lead", "fax_schedule_tail",
            )},
            fax_schedule_enabled=True, services_decoders=["fax", "ft8"],
        )
        self.clock = Mock()
        self.clock.now.return_value = datetime(2026, 12, 27, 3, 0, tzinfo=timezone.utc)
        self.source = Mock()
        self.source.getProps.return_value = self.props
        self.source.getState.return_value = self.states.RUNNING
        self.source.isAvailable.return_value = True
        self.source.getName.return_value = "Fake SDR"
        self.source.getProfileName.return_value = "HF"

        for patcher in (
            patch.object(Config, "get", return_value=self.config),
            patch.object(self.module, "datetime", self.clock),
            patch.object(self.module.threading, "Timer", FakeTimer),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.handler = self.module.ServiceHandler(self.source)
        self.handler.setupService = Mock(side_effect=lambda dial, _: self.Chain(dial["mode"], dial["frequency"]))
        self.addCleanup(self.handler.shutdown)
        self.handler.startupTimer.fire()

    def test_fax_stop_log_records_source_trigger(self):
        with self.assertLogs(self.module.logger, level="INFO") as log:
            self.handler.onStateChange(self.states.STOPPING)
        self.assertTrue(any("SDR stopping" in line and "6338600" in line for line in log.output))

    def test_automatic_window_does_not_restart_continuous_service(self):
        continuous, = self.handler.services
        fax = self.handler.scheduledFax.services[6338600]
        self.assertEqual(self.handler.setupService.call_count, 2)
        self.clock.now.return_value = datetime(2026, 12, 27, 4, 0, tzinfo=timezone.utc)
        self.handler.faxPollTimer.fire()
        self.assertEqual(self.handler.setupService.call_count, 2)
        self.clock.now.return_value = datetime(2026, 12, 27, 6, 0, tzinfo=timezone.utc)
        self.handler.faxPollTimer.fire()
        fax.stop.assert_called_once()
        continuous.stop.assert_not_called()
        self.assertEqual(self.handler.getActiveServices(), [(continuous, False)])
        self.clock.now.return_value = datetime(2026, 12, 27, 8, 0, tzinfo=timezone.utc)
        self.handler.faxPollTimer.fire()
        self.assertEqual(self.handler.setupService.call_count, 3)
        continuous.stop.assert_not_called()

    def test_live_disable_and_enable_schedule_preserves_other_services(self):
        continuous, = self.handler.services
        fax = self.handler.scheduledFax.services[6338600]
        self.config["fax_schedule_enabled"] = False
        self.handler.faxPollTimer.fire()
        fax.stop.assert_called_once()
        continuous.stop.assert_not_called()
        self.config["fax_schedule_enabled"] = True
        self.handler.faxPollTimer.fire()
        self.assertTrue(self.handler.scheduledFax.services)
        continuous.stop.assert_not_called()

    def test_source_shutdown_cancels_poll_and_stale_callback_is_inert(self):
        timer = self.handler.faxPollTimer
        fax = self.handler.scheduledFax.services[6338600]
        self.source.getState.return_value = self.states.STOPPING
        self.handler.onStateChange(self.states.STOPPING)
        self.assertTrue(timer.cancelled)
        fax.stop.assert_called_once()
        timer.fire()
        self.assertFalse(self.handler.scheduledFax.services)
        self.assertIsNone(self.handler.faxPollTimer)
        self.assertEqual(self.handler.setupService.call_count, 2)

    def test_scheduled_status_entries(self):
        self.module.Services.handlers = {"fake": self.handler}
        entries = self.module.Services.listAll()
        self.assertEqual({(e["mode"], e["freq"], e["scheduled"]) for e in entries}, {
            ("ft8", 7074000, False), ("fax", 6338600, True),
        })

    def test_no_continuous_dials_does_not_disable_scheduler(self):
        self.config["services_decoders"] = ["fax"]
        self.handler.startupTimer.fire()
        self.assertFalse(self.handler.services)
        self.assertEqual(set(self.handler.scheduledFax.services), {6338600})

    def test_night_profile_boston_start_preserves_northwood_and_point_reyes(self):
        self.clock.now.return_value = datetime(2027, 1, 1, 2, 24, tzinfo=timezone.utc)
        self.config["fax_schedule_stations"] = ["NMF", "NMC", "GYA", "NMG"]
        self.props["center_freq"], self.props["samp_rate"] = 6150000, 6000000
        self.module.Resampler = Mock(side_effect=lambda *a, **kw: Mock())
        self.handler.setupService.reset_mock()
        self.handler.startupTimer.fire()
        sources = {c.args[0]["frequency"]: c.args[1] for c in self.handler.setupService.call_args_list}
        self.assertIsNot(sources[4608100], sources[4344100])
        running = self.handler.scheduledFax.services
        kept = {f: running[f] for f in (4608100, 4344100)}
        self.assertNotIn(4233100, running)
        for minute in (28, 30, 31):
            self.clock.now.return_value = datetime(2027, 1, 1, 2, minute, 4, tzinfo=timezone.utc)
            self.handler.faxPollTimer.fire()
            self.assertIn(4233100, running)
            for freq, decoder in kept.items():
                self.assertIs(running[freq], decoder)
                decoder.stop.assert_not_called()
                sources[freq].stop.assert_not_called()

    def use_day_profile(self):
        """10 MHz wide profile at 18:00 UTC, with several fax stations active."""
        self.clock.now.return_value = datetime(2026, 12, 31, 18, 30, tzinfo=timezone.utc)
        self.config["fax_schedule_stations"] = ["NMF", "NMG", "NMC", "NOJ", "KVM70", "DWD", "GYA"]
        self.props["center_freq"], self.props["samp_rate"] = 15000000, 10000000
        self.module.Resampler = Mock(side_effect=lambda *a, **kw: Mock())
        self.handler.setupService.reset_mock()
        self.handler.startupTimer.fire()
        return {
            call.args[0]["frequency"]: call.args[1]
            for call in self.handler.setupService.call_args_list if call.args[0]["mode"] == "fax"
        }

    def test_nearby_frequencies_share_a_resampler(self):
        sources = self.use_day_profile()
        self.assertEqual(set(sources), {
            11084600, 11088100, 12748100, 12784100, 12788000, 13880600, 16133100, 17144500, 17149300,
        })
        self.assertIs(sources[11084600], sources[11088100])
        self.assertIs(sources[12748100], sources[12788000])
        self.assertIs(sources[17144500], sources[17149300])
        self.assertEqual(self.module.Resampler.call_count, 5)
        self.assertNotIn(self.source, sources.values())
        for call in self.module.Resampler.call_args_list:
            props, passband = call.args[0], call.kwargs["passband"]
            self.assertGreaterEqual(props["samp_rate"], 2 * passband)

    def test_shared_resampler_outlives_all_but_its_last_decoder(self):
        sources = self.use_day_profile()
        shared, services = sources[17144500], self.handler.scheduledFax.services
        kept = services[17149300]
        # NMG ends 20:45 plus tail, NMC continues until 22:14
        self.clock.now.return_value = datetime(2026, 12, 31, 21, 30, tzinfo=timezone.utc)
        self.handler.faxPollTimer.fire()
        self.assertNotIn(17144500, services)
        self.assertIs(services[17149300], kept)
        kept.stop.assert_not_called()
        shared.stop.assert_not_called()
        order = Mock()
        order.attach_mock(kept.stop, "decoder")
        order.attach_mock(shared.stop, "resampler")
        self.clock.now.return_value = datetime(2026, 12, 31, 22, 50, tzinfo=timezone.utc)
        self.handler.faxPollTimer.fire()
        self.assertEqual([call[0] for call in order.mock_calls], ["decoder", "resampler"])

    def test_returning_decoder_joins_the_running_resampler(self):
        shared = self.use_day_profile()[12748100]
        # NOJ 12410.6 kHz starts 21:50 and belongs to the group of NMF/NMC
        self.clock.now.return_value = datetime(2026, 12, 31, 22, 0, tzinfo=timezone.utc)
        self.handler.faxPollTimer.fire()
        dial, source = self.handler.setupService.call_args_list[-1].args
        self.assertEqual(dial["frequency"], 12410600)
        self.assertIs(source, shared)

    def test_stopping_services_and_failed_start_release_resamplers(self):
        resamplers = set(self.use_day_profile().values())
        self.handler.stopServices()
        for resampler in resamplers:
            resampler.stop.assert_called_once()
        self.assertFalse(self.handler.faxResamplers)
        self.handler.setupService.side_effect = RuntimeError("no decoder")
        self.handler.startupTimer.fire()
        self.assertFalse(self.handler.scheduledFax.services)
        self.assertFalse(self.handler.faxResamplers)

    def test_narrow_profile_reads_the_source_directly(self):
        self.module.Resampler = Mock()
        self.props["center_freq"], self.props["samp_rate"] = 6338000, 90000
        self.handler.setupService.reset_mock()
        self.handler.startupTimer.fire()
        self.assertIs(self.handler.setupService.call_args_list[-1].args[1], self.source)
        self.module.Resampler.assert_not_called()


if __name__ == "__main__":
    main()
