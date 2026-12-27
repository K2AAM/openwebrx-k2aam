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


if __name__ == "__main__":
    main()
