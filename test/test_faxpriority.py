"""Exercise the real receiver message handlers without loading native DSP."""
import ast
import json
from pathlib import Path
import time
import unittest
from unittest.mock import Mock, patch

from owrx import faxpriority
from owrx.config import Config


def receiver_client():
    tree = ast.parse((Path(__file__).resolve().parents[1] / "owrx/connection.py").read_text())
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "OpenWebRxReceiverClient")
    cls.bases = []
    cls.body = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in {
        "handleTextMessage", "setProfile", "_allowed", "write_cpu_usage"
    }]
    namespace = dict(json=json, time=time, faxpriority=faxpriority, logger=Mock(), log_profile_request=Mock())
    exec(compile(ast.Module(body=[cls], type_ignores=[]), "<receiver>", "exec"), namespace)
    return namespace[cls.name]()


class PriorityReceiverTests(unittest.TestCase):
    def setUp(self):
        self.config = {"fax_priority": True}
        config = patch.object(Config, "get", return_value=self.config)
        config.start()
        self.addCleanup(config.stop)
        c = self.client = receiver_client()
        c.stack = dict(magic_key="", allow_center_freq_changes=True, bot_ban_enabled=False)
        c.setSdr = Mock()
        c.sdr = Mock(spec=["getProfileId", "isLocked", "getProps", "getId", "activateProfile", "setCenterFreq"])
        c.sdr.isLocked.return_value = False
        c.sdr.getProfileId.return_value = "hf0"
        c.sdr.getId.return_value = "rspdx"
        c.sdr.getProps.return_value = dict(center_freq=6150000)
        c.send, c.mp_send, c.conn, c.getDsp = Mock(), Mock(), Mock(), Mock()
        c.lastProfileChange = c.robotAlert = 0
        c.resetSdr, c.write_log_message = Mock(), Mock()
        self.token = faxpriority.begin(c.sdr)

    def message(self, kind, **params):
        self.client.handleTextMessage(None, json.dumps(dict(type=kind, params=params)))

    @patch("owrx.gain_control._signed_in", return_value=False)
    def test_public_override_rejected_and_dsp_unaffected(self, signed):
        c = self.client
        self.message("selectprofile", profile="rspdx|hf10", fax_override=True)
        self.message("setfrequency", frequency=3750000, fax_override=True)
        c.sdr.activateProfile.assert_not_called()
        c.sdr.setCenterFreq.assert_not_called()
        self.assertIsNone(c.send.call_args.args[0]["value"]["request"])
        self.message("dspcontrol", offset_freq=9000)
        c.getDsp().setProperties.assert_called_once_with({"offset_freq": 9000})
        faxpriority.finish(c.sdr, self.token)
        c.write_cpu_usage(15)
        c.mp_send.assert_called_with({"type": "fax_priority", "value": None})
        self.message("selectprofile", profile="rspdx|hf10")
        c.sdr.activateProfile.assert_called_once_with("hf10")

    @patch("owrx.gain_control._signed_in", return_value=True)
    def test_override_is_explicit_and_obeys_key_and_session(self, signed):
        c = self.client
        c.stack["magic_key"] = "test"
        c.sdr.isLocked.return_value = True
        self.message("selectprofile", profile="rspdx|hf10", fax_override=True)
        c.resetSdr.assert_called_once()
        self.message("selectprofile", profile="rspdx|hf10", key="test")
        self.assertEqual(c.send.call_args.args[0]["value"]["request"], {"profile": "rspdx|hf10"})
        signed.return_value = False
        self.message("selectprofile", profile="rspdx|hf10", key="test", fax_override=True)
        c.sdr.activateProfile.assert_not_called()
        signed.return_value = True
        self.message("selectprofile", profile="rspdx|hf10", key="test", fax_override=True)
        c.sdr.activateProfile.assert_called_once_with("hf10")
        self.message("setfrequency", frequency=3750000, key="test")
        c.sdr.setCenterFreq.assert_not_called()
        self.config["fax_priority"] = False
        self.message("setfrequency", frequency=3750000, key="test")
        c.sdr.setCenterFreq.assert_called_once_with(3750000)
