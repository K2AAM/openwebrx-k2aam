"""Monitor state and decoder logs without native DSP or receiver hardware."""
import importlib.util
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch, call

from owrx.log import LogPipe, log_profile_request, profile_client


class ReceiverHealthTests(TestCase):
    def test_profile_request_labels_and_metadata(self):
        logger, source = Mock(), Mock()
        source.getProps.return_value = {"profile_id": "hf0"}
        source.getId.return_value = "rspdx"
        source.getProfiles.return_value = {"80m": {"center_freq": 3750000, "samp_rate": 2000000}}
        for client, expected in [("openwebrx.js", "receiver-page"), ("k2aam-compare", "radioops-compare"),
                                 ("k2aam-noise-logger", "noise-logger"), ("k2aam-beacons", "radioops-beacons"),
                                 ("other\nunsafe", "other")]:
            self.assertEqual(profile_client({"client": client}), expected)
        log_profile_request(logger, source, "hf0", "scheduler")
        log_profile_request(logger, source, "missing", "scheduler")
        logger.info.assert_not_called()
        log_profile_request(logger, source, "80m", "client:receiver-page")
        self.assertEqual(logger.info.call_args.args[1:],
                         ("client:receiver-page", "rspdx", "hf0", "80m", 3750000, 2000000))

    def test_decoder_bytes_do_not_stop_reader(self):
        logger = Mock()
        pipe = LogPipe(20, logger, "decoder")
        try:
            os.write(pipe.fileno(), b"bad \xb0\nvalid \xc2\xb0\nstill here")
        finally:
            pipe.close()
            pipe.join(2)
        self.assertFalse(pipe.is_alive())
        self.assertTrue(pipe.pipeReader.closed)
        self.assertEqual(logger.log.call_args_list,
                         [call(20, r"decoder: bad \xb0"), call(20, "decoder: valid °"), call(20, "decoder: still here")])

    def test_live_schedule_not_last_selection(self):
        sdr, scheduler = Mock(), Mock()
        sdr.getProfiles.return_value = {
            key: dict(name=name, center_freq=15000000, samp_rate=6000000)
            for key, name in [("uhf", "70cm"), ("hf10", "HF 12-18 MHz")]}
        sdr.getId.return_value = "rspdx"
        sdr.getProfileId.return_value = "uhf"
        scheduler.source = sdr
        scheduler.currentEntry.getProfile.return_value = "uhf"
        scheduler.schedule.getCurrentEntry.return_value.getProfile.return_value = "hf10"
        modules = {
            "owrx.controllers.receiverid": SimpleNamespace(ReceiverIdController=object),
            "owrx.sdr": SimpleNamespace(SdrService=object),
            "owrx.client": SimpleNamespace(ClientRegistry=object),
            "owrx.service": SimpleNamespace(Services=SimpleNamespace(schedulers={"rspdx":scheduler})),
        }
        with patch.dict(sys.modules, modules):
            path = Path(__file__).parents[1] / "owrx/controllers/status.py"
            spec = importlib.util.spec_from_file_location("owrx.controllers.health_fixture", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            status = module.StatusController()
            status.getListeners = lambda: [SimpleNamespace(sdr=sdr)]
            result = status.getReceiverStats(sdr)
            self.assertEqual(result["listeners"], 1)
            self.assertEqual(result["active_profile_id"], "uhf")
            self.assertEqual(result["scheduled_profile_id"], "hf10")
            self.assertEqual(result["scheduled_profile"], "HF 12-18 MHz")
            scheduler.schedule.getCurrentEntry.return_value = None
            self.assertNotIn("scheduled_profile_id", status.getReceiverStats(sdr))
            scheduler.schedule.getCurrentEntry.side_effect = ValueError("bad schedule")
            self.assertEqual(status.getReceiverStats(sdr)["listeners"], 1)
            sdr.activateProfile.assert_not_called()
