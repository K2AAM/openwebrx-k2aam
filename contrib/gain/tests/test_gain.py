"""Gain control against the real SDRplay source class; only the radio, the DSP library and the browser are faked."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
try:
    import pycsdr  # noqa: F401
except ImportError:
    for name in ("pycsdr", "pycsdr.modules", "pycsdr.types", "csdr", "csdr.module", "csdr.chain", "csdr.chain.fft"):
        sys.modules.setdefault(name, mock.MagicMock())

from owrx import gain_control as gain
from owrx import antenna_switcher
from owrx.controllers.session import SessionStorage
from owrx.property import PropertyLayer
from owrx.source import SdrClientClass, SdrSourceEventClient
from owrx.source.sdrplay import SdrplaySource


class Radio:
    """The connector's control socket. Keeps the setting it was given last, as the driver does."""

    def __init__(self):
        self.lines, self.now = [], {}

    def sendall(self, data):
        for line in data.decode().splitlines():
            key, value = line.split(":", 1)
            self.lines.append(line)
            if key == "settings":
                self.now.update(p.split("=") for p in value.split(",") if p)
            else:
                self.now[key] = value

    def close(self):
        pass


def device(**extra):
    profiles = PropertyLayer(
        p20=PropertyLayer(name="20m", center_freq=14200000, samp_rate=250000, start_freq=14200000, start_mod="usb",
                          rf_gain=40.0, rfgain_sel=4),
        p40=PropertyLayer(name="40m", center_freq=7200000, samp_rate=250000, start_freq=7200000, start_mod="lsb",
                          rf_gain=33.0, rfgain_sel=2),
        bare=PropertyLayer(name="bare", center_freq=5000000, samp_rate=250000, start_freq=5000000, start_mod="am"),
        hdr=PropertyLayer(name="LF", center_freq=340000, samp_rate=500000, start_freq=340000, start_mod="cw",
                          rf_gain=40, rfgain_sel=0, hdr_ctrl=True),
    )
    return PropertyLayer(name="RSPdx-R2", type="sdrplay", enabled=True, profiles=profiles, **extra)


class Client(SdrSourceEventClient):
    def __init__(self, source, magic="", cookie=None):
        self.sdr, self.stack, self.got = source, {"magic_key": magic}, []
        self.conn = SimpleNamespace(handler=SimpleNamespace(headers={"Cookie": cookie} if cookie else {}))

    def getClientClass(self):
        return SdrClientClass.USER

    def send(self, message):
        self.got.append(message["value"])


class GainTests(unittest.TestCase):
    def setUp(self):
        config = PropertyLayer(report_radio=False)
        patches = [mock.patch("owrx.config.Config.get", return_value=config),
                   mock.patch.object(antenna_switcher, "CONFIG_PATH", Path("/nonexistent")),
                   mock.patch.object(SdrplaySource, "start"), mock.patch.object(SdrplaySource, "stop"),
                   mock.patch.object(gain, "MIN_INTERVAL", 0),
                   mock.patch("owrx.users.UserList.getSharedInstance", return_value={
                       "adam": SimpleNamespace(is_enabled=lambda: True, must_change_password=False),
                       "new": SimpleNamespace(is_enabled=lambda: True, must_change_password=True),
                       "gone": SimpleNamespace(is_enabled=lambda: False, must_change_password=False)})]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.build()

    def build(self, **extra):
        self.source = SdrplaySource("dx", device(**extra))
        self.source.activateProfile("p20")
        self.source.monitor, self.radio = object(), Radio()
        self.source.controlSocket = self.radio
        self.admin = self.client("adam")
        self.visitor = Client(self.source)
        self.source.addClient(self.admin)
        self.source.addClient(self.visitor)
        self.addCleanup(lambda: gain.release(self.source, getattr(self.source, "_gain_override", None), "test over"))

    def client(self, user, **kw):
        key = SessionStorage.getSharedInstance().startSession({"user": user})
        return Client(self.source, cookie="theme=x; owrx-session=" + key, **kw)

    @unittest.skipUnless(Path("/proc/net/tcp").exists(), "Linux TCP ownership")
    def test_fleet_peer(self):
        import os
        import socket
        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            server.listen()
            with socket.create_connection(server.getsockname()) as peer, server.accept()[0] as inbound:
                self.admin.conn.handler.connection = inbound
                self.admin.conn.receiver_lab = True
                with mock.patch("pwd.getpwnam", return_value=SimpleNamespace(pw_uid=os.getuid())):
                    self.assertTrue(gain._fleet_peer(self.admin))
                with mock.patch("pwd.getpwnam", return_value=SimpleNamespace(pw_uid=os.getuid()+1)):
                    self.assertFalse(gain._fleet_peer(self.admin))

    def test_sweep(self):
        self.build(antenna_labels="Loop")
        s = self.source
        def trial():
            gain.handle_sweep(self.admin, dict(type="lab_trial", params=dict(
                profile=["dx", "p20", 14200000, 250000, None], rf_step=2, if_reduction=45)))
            return self.admin.got[-1]
        self.assertIn("error", trial())
        with mock.patch.object(gain, "_fleet_peer", return_value=True):
            self.assertIn("error", trial())
            s.removeClient(self.visitor)
            with mock.patch("owrx.faxpriority.status", return_value={"pages": 1}):
                self.assertIn("Weather Fax Priority", trial()["error"])
                self.assertEqual(s.getProps()["rf_gain"], 40)
            self.assertEqual(trial(), {"ok": True})
            self.assertEqual(s.getProps()["rf_gain"], 45)
            self.assertTrue(gain.end_sweep(self.admin))
            self.assertEqual(s.getProps()["rfgain_sel"], 4)
            self.assertEqual(trial(), {"ok": True})
            s.addClient(self.visitor)
            self.assertFalse(gain.end_sweep(self.admin))
            self.assertEqual(s.getProps()["rf_gain"], 40)
            self.assertIsNone(s._gain_override)

    def get(self, client=None, **params):
        client = client or self.admin
        gain.handle_gain_message(client, {"type": "k2aam_getgain", "params": params})
        return client.got[-1]

    def set(self, client=None, **params):
        client = client or self.admin
        params.setdefault("sdr_id", "dx")
        gain.handle_gain_message(client, {"type": "k2aam_setgain", "params": params})
        return client.got[-1]

    # what is shown
    def test_shows_the_stations_setting(self):
        s = self.get()
        self.assertEqual((s["agc"], s["if_reduction"], s["rf_step"], s["setpoint"], s["held"], s["allowed"], s["ready"]),
                         (False, 40, 4, -30, False, True, True))
        self.assertEqual((s["rf_db"], s["rf_max"]), (None, 27))     # not known to be an RSPdx: steps only

    def test_a_radio_without_settings_starts_on_agc(self):
        self.source.activateProfile("bare")
        s = self.get()
        self.assertEqual((s["agc"], s["if_reduction"], s["rf_step"]), (True, None, 0))

    def test_rf_steps_in_dB_follow_band_and_hdr(self):
        self.build(antenna_labels="Loop")
        self.assertEqual((self.get()["rf_db"][4], self.get()["rf_max"]), (12, 19))
        self.source.activateProfile("p40")
        self.assertEqual((self.get()["rf_db"][6], self.get()["rf_max"]), (24, 18))
        self.source.activateProfile("hdr")
        self.assertEqual((self.get()["rf_db"][6], self.get()["rf_max"]), (18, 21))

    def test_other_radios_are_unsupported(self):
        with mock.patch.object(SdrplaySource, "getDriver", return_value="airspyhf"):
            self.assertFalse(self.get()["supported"])
            self.assertIn("SDRplay", self.set(agc=True)["error"])
        self.assertEqual(self.radio.lines, [])
        self.assertFalse(self.get(Client(None))["supported"])

    # who may
    def test_everyone_may_unless_the_station_says_no(self):
        self.assertTrue(self.get(self.visitor)["allowed"])
        self.assertTrue(self.set(self.visitor, auto=True)["agc"])

    def test_visitors_see_but_cannot_change(self):
        self.build(gain_public=False)
        self.assertFalse(self.get(self.visitor)["allowed"])
        self.assertIn("does not let", self.set(self.visitor, agc=True)["error"])
        for who in (self.client("new"), self.client("gone"), self.client("nobody"),
                    Client(self.source, cookie="owrx-session=guess"), Client(self.source, cookie=";;=,\x01")):
            self.assertIn("does not let", self.set(who, agc=True)["error"])
        # an empty magic key means none is set, not that anyone may
        self.assertIn("does not let", self.set(self.visitor, agc=True, key="")["error"])
        self.assertEqual(self.radio.lines, [])

    def test_the_magic_key_also_works(self):
        self.build(gain_public=False)
        keyed = Client(self.source, magic="secret")
        self.assertIn("does not let", self.set(keyed, agc=True, key="wrong")["error"])
        self.assertTrue(self.set(keyed, agc=True, key="secret")["agc"])

    def test_signing_out_counts_at_once(self):
        self.build(gain_public=False)
        key = self.admin.conn.handler.headers["Cookie"].split("owrx-session=")[1]
        SessionStorage.getSharedInstance().dropSession(key)
        self.assertIn("does not let", self.set(agc=True)["error"])

    # what reaches the radio
    def test_agc_on_and_off(self):
        self.assertTrue(self.set(agc=True)["agc"])
        self.assertEqual(self.radio.lines, ["rf_gain:auto"])
        s = self.set(agc=False)
        self.assertEqual((s["agc"], s["if_reduction"], s["held"]), (False, 40, True))
        # one dB off first: the driver skips a value it thinks it already has
        self.assertEqual(self.radio.lines[1:], ["rf_gain:41", "rf_gain:40"])

    def test_manual_gain_target_and_rf(self):
        s = self.set(if_reduction=52, rf_step=7)
        self.assertEqual((s["if_reduction"], s["rf_step"], s["station"]["if_reduction"], s["station"]["rf_step"]), (52, 7, 40, 4))
        self.assertEqual((self.radio.now["rf_gain"], self.radio.now["rfgain_sel"]), ("52", "7"))
        self.set(agc=True, setpoint=-45)
        self.assertEqual((self.radio.now["rf_gain"], self.radio.now["agc_setpoint"]), ("auto", "-45"))

    # the one knob on the page
    def test_the_knob_moves_if_first_then_rf_steps(self):
        self.build(antenna_labels="Loop")            # an RSPdx: 40 IF + step 4 = 12 dB at 14 MHz
        s = self.get()
        self.assertEqual((s["reduction"], s["reduction_min"], s["reduction_max"]), (52, 20, 119))
        last = None
        for total in range(20, 120):
            s = self.set(reduction=total)
            self.assertNotIn("error", s)
            self.assertTrue(20 <= s["if_reduction"] <= 59)
            self.assertEqual(s["reduction"], total, "every dB of the travel is really there")
            if 32 <= total <= 71:
                self.assertEqual(s["rf_step"], 4, "the station's RF step stays while the IF gain can do it")
            if last is not None:
                self.assertGreaterEqual(s["rf_step"], last)
            last = s["rf_step"]
        for bad in (19, 120, 50.5, "50", True):
            self.assertIn("error", self.set(reduction=bad))

    def test_the_knob_without_known_rf_steps(self):
        s = self.get()
        self.assertEqual((s["reduction"], s["reduction_min"], s["reduction_max"]), (40, 20, 59))
        self.assertEqual(self.set(reduction=50)["if_reduction"], 50)
        self.assertNotIn("rfgain_sel", self.radio.now)

    def test_auto_and_back_to_manual(self):
        self.build(antenna_labels="Loop")
        self.set(reduction=100)
        s = self.set(auto=True)
        self.assertEqual((s["agc"], s["reduction"], s["rf_step"]), (True, None, 4))     # Auto starts from the station's RF step
        s = self.set(auto=False)
        self.assertEqual((s["agc"], s["reduction"]), (False, 52))
        self.source.activateProfile("bare")
        self.assertTrue(self.get()["agc"])
        self.assertEqual(self.set(auto=False)["if_reduction"], 40)

    def test_goes_back_after_half_an_hour(self):
        now = [1000.0]
        with mock.patch.object(gain.threading, "Timer") as timer, mock.patch.object(gain.time, "monotonic", lambda: now[0]):
            self.assertEqual(self.set(reduction=50)["seconds_left"], 1800)
            self.assertEqual(timer.call_args[0][0], 1800)
            override = self.source._gain_override
            now[0] += 1200
            self.set(reduction=48)                          # moved again: the half hour starts over
            now[0] += 600
            self.assertEqual(self.get()["seconds_left"], 1200)
            override.onHold()
            self.assertTrue(self.get()["held"])
            self.assertEqual(timer.call_args[0][0], 1200)
            now[0] += 1200
            override.onHold()
            self.assertFalse(self.get()["held"])
            override.onHold()                               # late and harmless
        self.assertEqual(float(self.radio.now["rf_gain"]), 40)

    def test_tells_the_stations_agc_speeds(self):
        self.visitor.stack.update(ssb_agc_profile="Fast", am_agc_profile="Laggy")
        self.assertEqual(self.get(self.visitor)["agc_profiles"], {"ssb": "fast", "am": "slow"})

    def test_refuses_nonsense(self):
        for bad in (dict(if_reduction=19), dict(if_reduction=60), dict(if_reduction=40.5), dict(if_reduction="40"),
                    dict(if_reduction=True), dict(rf_step=-1), dict(rf_step=28), dict(setpoint=1), dict(setpoint=-61),
                    dict(agc="yes"), dict(agc=True, if_reduction=30), {}, dict(agc=True, sdr_id="other")):
            self.assertIn("error", self.set(**bad), bad)
        gain.handle_gain_message(self.admin, {"type": "k2aam_setgain"})
        self.assertIn("error", self.admin.got[-1])
        self.source.monitor = None
        self.assertIn("not running", self.set(agc=True)["error"])
        self.assertEqual(self.radio.lines, [])
        self.assertFalse(self.get()["held"])

    def test_profiles_are_never_edited(self):
        self.set(if_reduction=52, rf_step=7)
        profile = self.source.getProfiles()["p20"]
        self.assertEqual((profile["rf_gain"], profile["rfgain_sel"]), (40.0, 4))

    def test_everyone_is_told_but_not_what_they_may_do(self):
        self.set(if_reduction=52)
        self.assertEqual(self.visitor.got[-1]["if_reduction"], 52)
        self.assertNotIn("allowed", self.visitor.got[-1])

    # going back
    def test_back_to_the_stations_setting(self):
        self.set(agc=True, rf_step=9)
        s = self.set(station=True)
        self.assertEqual((s["held"], s["agc"], s["if_reduction"], s["rf_step"]), (False, False, 40, 4))
        self.assertEqual((float(self.radio.now["rf_gain"]), self.radio.now["rfgain_sel"]), (40, "4"))
        self.assertEqual([l for l in self.radio.lines if l.startswith("rf_gain")][-2:], ["rf_gain:41", "rf_gain:40.0"])
        self.assertNotIn("error", self.set(station=True))       # twice is fine

    def test_going_back_when_the_station_leaves_a_setting_out(self):
        self.source.activateProfile("bare")
        self.assertIn("Turn AGC off", self.set(if_reduction=30)["error"])
        self.assertNotIn("error", self.set(agc=False, if_reduction=30, rf_step=9, setpoint=-50))
        self.set(station=True)
        self.assertEqual((self.radio.now["rf_gain"], self.radio.now["rfgain_sel"], self.radio.now["agc_setpoint"]), ("None", "0", "-30"))

    def test_changing_profile_ends_it(self):
        self.set(if_reduction=52, rf_step=9)
        self.source.activateProfile("p40")
        s = self.get()
        self.assertEqual((s["held"], s["if_reduction"], s["rf_step"]), (False, 33, 2))
        self.assertEqual((float(self.radio.now["rf_gain"]), self.radio.now["rfgain_sel"]), (33, "2"))
        self.source.activateProfile("p20")
        self.assertEqual(float(self.radio.now["rf_gain"]), 40)
        self.assertEqual(sum(1 for la in self.source.getProps().layers if la["priority"] == -9), 0)

    def test_ends_after_the_last_listener_but_survives_a_reload(self):
        with mock.patch.object(gain.threading, "Timer") as timer:
            self.set(if_reduction=52)
            override = self.source._gain_override
            self.source.removeClient(self.visitor)
            self.assertNotIn(gain.EMPTY_SECONDS, [c[0][0] for c in timer.call_args_list])
            self.source.removeClient(self.admin)
            self.assertEqual(timer.call_args[0][0], gain.EMPTY_SECONDS)
            self.source.addClient(self.admin)               # the page was reloaded
            timer.return_value.cancel.assert_called()
            override.onEmpty()                              # and a timer that fired anyway does nothing
            self.assertTrue(self.get()["held"])
            self.source.removeClient(self.admin)
            override.onEmpty()
        self.assertFalse(self.get()["held"])
        self.assertEqual(float(self.radio.now["rf_gain"]), 40)
        self.assertNotIn(override, self.source.clients)

    def test_too_many_at_once(self):
        with mock.patch.object(gain, "MIN_INTERVAL", 60):
            self.assertNotIn("error", self.set(if_reduction=45))
            self.assertIn("Too many", self.set(if_reduction=46)["error"])


if __name__ == "__main__":
    unittest.main()
