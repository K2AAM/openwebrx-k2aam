"""No physical receiver or running services required."""
import json
import sys
import tempfile
import threading
import unittest
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
from unittest.mock import Mock, patch

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
import fleet
from receiver_lab import ReceiverLab, pair, reference

loader = SourceFileLoader("lab_probe", str(root.parent / "noise-logger/k2aam-noise-logger"))
probe = module_from_spec(spec_from_loader(loader.name, loader))
# The existing Fleet CI job has no numerical DSP stack or physical device.
with patch.dict(sys.modules, {"numpy": Mock(), "websocket": Mock()}):
    loader.exec_module(probe)
A = dict(name="one", host="local")
B = dict(name="two", host="elsewhere")
PAIR = (14200000, 14210000)
RESULT = dict(signal=-54, noise=-90, delta=36, ifgr=40, rfgr=3, offset=-20)


class LabTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lab = ReceiverLab(tmp.name, Mock(return_value=(RESULT, None)))

    def test_pair(self):
        self.assertEqual(pair(dict(zip(("at", "quiet"), PAIR))), PAIR)
        for q in (None, True, "14210000", 14205000, 100000000):
            with self.assertRaises(ValueError):
                pair(dict(at=PAIR[0], quiet=q))

    def test_channel_limits(self):
        for center in [PAIR[0], PAIR[1]+3000, 20000000]:
            with self.assertRaises(RuntimeError):
                probe.lab_window(center, 10000000, *PAIR)

    def test_linear_average(self):
        self.assertAlmostEqual(probe.meter_db([1e-6, 1e-6, 1e-5]), -53.98)
        for powers in ([], [1, 2], [0, 1, 1], [1, 2, float('nan')]):
            with self.assertRaises(RuntimeError):
                probe.meter_db(powers)

    def test_reference_absolute_and_gating(self):
        self.assertEqual(reference(RESULT, -73), -19)
        for change in [dict(ifgr="auto"), dict(ifgr=0), dict(delta=5), dict(held=True)]:
            with self.assertRaises(ValueError):
                reference(RESULT | change, -73)

    def test_independent_schedules(self):
        self.assertIsNone(self.lab.due([A, B]))
        self.lab.schedule(A, PAIR)
        self.assertIsNone(self.lab.due([B]))
        self.assertEqual(self.lab.due([B, A]), (A, PAIR))
        self.assertIsNone(self.lab.due([A]))
        self.lab.take(A, PAIR, scheduled=True)
        self.assertTrue(self.lab.snapshot(A)["rows"][0]["scheduled"])
        self.assertFalse(self.lab.snapshot(B)["rows"])
        self.assertFalse(self.lab.snapshot(dict(A, host="new"))["rows"])
        self.lab.schedule(A, None)
        self.assertIsNone(self.lab.snapshot(A)["plan"])

    def test_no_false_success(self):
        self.lab.ask.return_value = (None, "unknown request")
        with self.assertRaisesRegex(ValueError, "Update"):
            self.lab.take(A, PAIR)
        self.assertFalse(self.lab.snapshot(A)["rows"])

    def test_admin_required(self):
        handler = Mock(path="/api/lab")
        handler.admin.return_value = False
        with patch.object(fleet, "find", return_value=A), patch.object(fleet, "LAB", self.lab, create=True):
            fleet.Handler.care(handler, "guest", {"action":"sample"}, ["one"])
            handler.admin.assert_called_once()
            self.lab.ask.assert_not_called()

    def test_probe(self):
        o = Mock(lock=threading.Lock(), running=True, powers=[], revision=0, gain_held=True)
        o.ready.return_value = "sdr|hf"
        o.config.return_value = dict(center_freq=15100000, samp_rate=10000000, lab_ready=True, rf_gain=40)
        o.cfg = o.config.return_value
        def wait(n):
            if n == 2:
                o.powers.extend([1e-6 if len(o.ws.send.call_args_list)==3 else 1e-9]*10)
        with patch.object(probe, "fetch", return_value={"sdrs":[{"running":True}]}), \
                patch.object(probe,"Owrx",return_value=o), patch.object(probe.time,"sleep",side_effect=wait) as sleeper:
            result = probe.lab_read(*PAIR)
            self.assertEqual(result["delta"],30)
            self.assertTrue(result["held"])
            cmds = [json.loads(c.args[0]) for c in o.ws.send.call_args_list]
            self.assertEqual([c["type"] for c in cmds], ["k2aam_getgain"]+["dspcontrol"]*3)
            self.assertEqual(cmds[1]["params"]["offset_freq"],-900000)
            self.assertEqual(cmds[-1]["params"]["offset_freq"],-890000)
            o.close.assert_called_once()
            sleeper.side_effect = lambda _: setattr(o,"revision",1)
            with self.assertRaisesRegex(RuntimeError,"settings changed"):
                probe.lab_read(*PAIR)
            self.assertEqual(o.close.call_count,2)

    def test_trial_pinned_to_receiver_baseline(self):
        base = self.lab.take(A, PAIR)
        trial = dict(rf=3, ig=40, base=base["t"], total=6)
        for bad in [dict(trial, rf=-1), dict(trial, ig=0), dict(trial, ig=True), dict(trial, base=1)]:
            with self.assertRaises(ValueError):
                self.lab.take(A, PAIR, trial=bad)
        with self.assertRaises(ValueError):
            self.lab.take(B, PAIR, trial=trial)
        with self.assertRaises(ValueError):
            self.lab.take(A, PAIR, level=-73, trial=trial)
        entry = self.lab.take(A, PAIR, trial=trial)
        self.assertEqual(entry["trial"], base["t"])
        self.assertEqual(self.lab.ask.call_args.args[1], "lab-trial")
        self.lab.schedule(A, PAIR)
        with self.assertRaises(ValueError):
            self.lab.take(A, PAIR, trial=trial)

    def test_probe_restores_after_sample_error(self):
        o = Mock(lock=threading.Lock(), running=True, powers=[], revision=0)
        o.ready.return_value = "dx|hf"
        o.cfg = dict(center_freq=15100000, samp_rate=10000000, lab_ready=True, rf_gain=40, rfgain_sel=3)
        trial = dict(rf=3, ig=40, context=["dx|hf",15100000,10000000,None,40,3])
        with patch.object(probe, "fetch", return_value={"sdrs":[{"running":True}]}), \
                patch.object(probe,"Owrx",return_value=o), patch.object(probe.time,"sleep"), \
                patch.object(probe, "lab_command") as command:
            with self.assertRaisesRegex(RuntimeError, "Insufficient"):
                probe.lab_read(*PAIR, trial=trial)
            self.assertEqual([a.args[1] for a in command.call_args_list], ["lab_trial", "lab_restore"])
            o.close.assert_called_once()

    def test_schedule_skip_and_retry(self):
        self.lab.schedule(A, PAIR)
        self.lab.ask.return_value = ({"error":"Outside passband"}, None)
        self.lab.poll([A])
        self.assertEqual(self.lab.snapshot(A)["skipped"], "Outside passband")
        self.assertFalse(self.lab.snapshot(A)["rows"])
        self.lab.ask.return_value = (RESULT, None)
        with patch("receiver_lab.time.time", return_value=9999999999):
            self.lab.poll([A])
            self.assertIsNone(self.lab.snapshot(A)["skipped"])
            self.assertEqual(len(self.lab.snapshot(A)["rows"]), 1)
