"""AGC and gain controls for SDRplay receivers, on the receiver page.

A change is an in-memory property overlay, like the antenna switcher's: profiles
and settings.json are never written. The radio is shared, so a change is heard by
every listener. It ends when someone asks for the station's own setting, when the
profile changes, or a minute after the last listener has left.

Only someone who may change the station can use it: signed in to the settings
pages in the same browser, or holding the receiver's magic key if one is set.
Everyone else sees the setting but cannot change it.

SDRplay gains are gain *reductions*: a bigger number is less gain. The driver does
not report what the hardware did; the state sent out is what OpenWebRX asked for.
"""

import logging
import threading
import time
from http.cookies import CookieError, SimpleCookie

from owrx.property import PropertyLayer

_log = logging.getLogger(__name__)
_lock = threading.RLock()

KEYS = ("rf_gain", "rfgain_sel", "agc_setpoint")
IF_MIN, IF_MAX = 20, 59
SETPOINT_MIN, SETPOINT_MAX = -60, 0
# What the driver starts with when a setting is left out
DEFAULTS = {"rf_gain": "auto", "rfgain_sel": 0, "agc_setpoint": -30}
IF_DEFAULT = 40
RF_STEPS_MAX = 27
EMPTY_SECONDS = 60      # a page reload must not end a change
MIN_INTERVAL = 0.1

# RF gain reduction in dB for each step on the RSPdx and RSPdx-R2, by center frequency.
# From the "Gain Reduction Tables" of the SDRplay API specification 3.15.
_TAIL = [24, 27, 30, 33, 36, 39, 42, 45, 48, 51, 54, 57, 60]
RSPDX_HDR = [0, 3, 6, 9, 12, 15, 18, 21, 24, 25] + _TAIL[1:]
RSPDX_BANDS = [
    (12e6, [0, 3, 6, 9, 12, 15] + _TAIL),
    (50e6, [0, 3, 6, 9, 12, 15, 18] + _TAIL),
    (60e6, [0, 3, 6, 9, 12, 20, 23, 26, 29, 32, 35, 38] + list(range(44, 81, 3))),
    (250e6, [0, 3, 6, 9, 12, 15] + _TAIL + list(range(63, 85, 3))),
    (420e6, [0, 3, 6, 9, 12, 15, 18] + _TAIL + list(range(63, 85, 3))),
    (1000e6, [0, 7, 10, 13, 16, 19, 22, 25] + list(range(31, 68, 3))),
    (float("inf"), [0, 5, 8, 11, 14, 17, 20] + list(range(32, 66, 3))),
]
HDR_CENTERS = (135e3, 175e3, 220e3, 250e3, 340e3, 475e3, 516e3, 875e3, 1.125e6, 1.9e6)


class GainError(Exception):
    pass


def _rf_table(source):
    """dB for each RF step, or None when the radio is not known to be an RSPdx."""
    from owrx.antenna_switcher import AntennaError, _config, _device_config
    try:
        # The antenna buttons are only ever set up for an RSPdx or RSPdx-R2.
        if _device_config(source, _config()) is None:
            return None
    except AntennaError:
        return None
    props = source.getProps()
    center = props["center_freq"] if "center_freq" in props else None
    if not isinstance(center, (int, float)):
        return None
    if "hdr_ctrl" in props and props["hdr_ctrl"] is True and center in HDR_CENTERS:
        return RSPDX_HDR
    return next(table for limit, table in RSPDX_BANDS if center < limit)


def _number(value, fallback):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return fallback


def _describe(values):
    """The three settings in the form the page uses."""
    gain = values["rf_gain"]
    agc = gain is None or str(gain).lower() in ("auto", "none")
    return {
        "agc": agc,
        "if_reduction": None if agc else min(IF_MAX, max(IF_MIN, _number(gain, IF_DEFAULT))),
        "rf_step": _number(values["rfgain_sel"], DEFAULTS["rfgain_sel"]),
        "setpoint": _number(values["agc_setpoint"], DEFAULTS["agc_setpoint"]),
    }


def _lookup(props, key, skip=None):
    """The value in effect, or the one that would be without the layer `skip`. None if not set."""
    for layer in sorted(props.layers, key=lambda la: la["priority"]):
        if layer["props"] is not skip and key in layer["props"]:
            return layer["props"][key]
    return None


def _values(source, skip=None):
    values = {}
    for key in KEYS:
        value = _lookup(source.getProps(), key, skip)
        values[key] = DEFAULTS[key] if value is None else value
    return values


def _is_ready(source):
    return (getattr(source, "monitor", None) is not None
            and getattr(source, "controlSocket", None) is not None
            and source.isEnabled()
            and not source.isFailed())


def _signed_in(client):
    """True if this connection's browser is signed in to the settings pages."""
    from owrx.controllers.session import SessionStorage
    from owrx.users import UserList
    try:
        header = client.conn.handler.headers.get("Cookie")
        if not header:
            return False
        cookies = SimpleCookie(header)
        if "owrx-session" not in cookies:
            return False
        # Looked up on every request and not prolonged: a sign-out or an expired
        # session counts at once, and an open receiver page keeps none alive.
        session = SessionStorage.getSharedInstance().getSession(cookies["owrx-session"].value)
        if not session or "user" not in session:
            return False
        users = UserList.getSharedInstance()
        if session["user"] not in users:
            return False
        user = users[session["user"]]
        return user.is_enabled() and not user.must_change_password
    except (AttributeError, CookieError, KeyError):
        return False


def _may_change(client, params):
    # An empty magic key means "not set" and must not open this to every visitor.
    magic = client.stack["magic_key"] if "magic_key" in client.stack else ""
    if magic and isinstance(params, dict) and params.get("key") == magic:
        return True
    return _signed_in(client)


def _state(source):
    if source is None or not hasattr(source, "getDriver") or source.getDriver() != "sdrplay":
        return {"supported": False, "sdr_id": source.getId() if source else None}
    held = getattr(source, "_gain_override", None)
    table = _rf_table(source)
    state = _describe(_values(source))
    state.update({
        "supported": True,
        "sdr_id": source.getId(),
        "held": held is not None,
        "station": _describe(_values(source, held.layer if held else None)),
        "rf_db": table,
        "rf_max": len(table) - 1 if table else RF_STEPS_MAX,
        "ready": _is_ready(source),
    })
    return state


def _reply(client, state, allowed=None, error=None):
    value = dict(state)
    if allowed is not None:
        value["allowed"] = allowed
    if error:
        value["error"] = error
    client.send({"type": "k2aam_gain_state", "value": value})


def _broadcast(source, state, skip=None):
    """Tell every listener. Leaves `allowed` out: each page keeps what it was last told."""
    for client in list(getattr(source, "clients", [])):
        if client is not skip and getattr(client, "sdr", None) is source and hasattr(client, "send"):
            try:
                _reply(client, state)
            except Exception:
                _log.debug("could not update a listener", exc_info=True)


def _nudge(layer, reduction):
    # The driver compares a manual gain with the last one it was told, not with where
    # the AGC has moved it since, and skips "no change". One dB off first makes it act.
    layer["rf_gain"] = reduction - 1 if reduction >= IF_MAX else reduction + 1


def _make_override(source):
    from owrx.source import SdrBusyState, SdrClientClass, SdrSourceEventClient

    class Override(SdrSourceEventClient):
        """The overlay, and the reasons for it to end."""

        def __init__(self):
            self.layer = PropertyLayer()
            self.changed = float("-inf")
            self.timer = None
            props = source.getProps()
            self.profile = props["profile_id"] if "profile_id" in props else None
            # Negative priority keeps it above the active profile, clear of the antenna's -10.
            props.addLayer(-9, self.layer)
            self.sub = props.wireProperty("profile_id", self.onProfile)
            source.addClient(self)

        def getClientClass(self):
            return SdrClientClass.INACTIVE

        def onProfile(self, profile):
            if profile != self.profile:
                release(source, self, "the profile changed")

        def onBusyStateChange(self, state):
            if self.timer is not None:
                self.timer.cancel()
                self.timer = None
            if state is SdrBusyState.IDLE:
                self.timer = threading.Timer(EMPTY_SECONDS, self.onEmpty)
                self.timer.daemon = True
                self.timer.start()

        def onEmpty(self):
            if not source.hasClients(SdrClientClass.USER):
                release(source, self, "nobody is listening")

        def close(self):
            if self.timer is not None:
                self.timer.cancel()
            self.sub.cancel()
            source.removeClient(self)

    return Override()


def release(source, override, reason):
    """Go back to the station's own setting."""
    with _lock:
        if override is None or getattr(source, "_gain_override", None) is not override:
            return
        source._gain_override = None
        source._sweep_owner = None
        layer = override.layer
        props = source.getProps()
        # A setting that is simply left out is not sent to the radio, which would then
        # keep ours. So put the driver's own default there before taking the layer away.
        for key in ("rfgain_sel", "agc_setpoint"):
            if key in layer and _lookup(props, key, layer) is None:
                layer[key] = DEFAULTS[key]
        station = _describe(_values(source, layer))
        if "rf_gain" in layer and layer["rf_gain"] == "auto" and not station["agc"]:
            _nudge(layer, station["if_reduction"])
        props.removeLayer(layer)
        override.close()
        _log.info("receiver %s: gain back to the station's setting, %s", source.getId(), reason)
        _broadcast(source, _state(source))


def _whole(params, key, low, high):
    value = params[key]
    if type(value) is not int or not low <= value <= high:
        raise GainError("That gain setting is out of range.")
    return value


def _apply(source, params):
    current = _state(source)
    if params.get("station") is True:
        release(source, getattr(source, "_gain_override", None), "asked to")
        return
    wanted = {}
    if "agc" in params:
        if type(params["agc"]) is not bool:
            raise GainError("Invalid gain request.")
        if params["agc"]:
            wanted["rf_gain"] = "auto"
        elif "if_reduction" not in params:
            wanted["rf_gain"] = IF_DEFAULT if current["agc"] else current["if_reduction"]
    if "if_reduction" in params:
        if params.get("agc", current["agc"]):
            raise GainError("Turn AGC off to set the IF gain by hand.")
        wanted["rf_gain"] = _whole(params, "if_reduction", IF_MIN, IF_MAX)
    if "rf_step" in params:
        wanted["rfgain_sel"] = _whole(params, "rf_step", 0, current["rf_max"])
    if "setpoint" in params:
        wanted["agc_setpoint"] = _whole(params, "setpoint", SETPOINT_MIN, SETPOINT_MAX)
    if not wanted:
        raise GainError("Invalid gain request.")

    override = getattr(source, "_gain_override", None)
    if override is None:
        override = source._gain_override = _make_override(source)
    if time.monotonic() - override.changed < MIN_INTERVAL:
        raise GainError("Too many changes at once. Try again.")
    if current["agc"] and wanted.get("rf_gain", "auto") != "auto":
        _nudge(override.layer, wanted["rf_gain"])
    for key, value in wanted.items():
        override.layer[key] = value
    override.changed = time.monotonic()
    _log.info("receiver %s: gain set to %s (until the profile changes)", source.getId(), wanted)


def handle_gain_message(client, message):
    """Called for k2aam_getgain and k2aam_setgain messages from the receiver page."""
    source = getattr(client, "sdr", None)
    params = message.get("params")
    state = {"supported": False, "sdr_id": source.getId() if source else None}
    allowed = False
    try:
        with _lock:
            state = _state(source)
            allowed = bool(state["supported"]) and _may_change(client, params)
            if message.get("type") == "k2aam_getgain":
                _reply(client, state, allowed)
                return
            if not state["supported"]:
                raise GainError("Gain control works with SDRplay receivers only.")
            if not isinstance(params, dict):
                raise GainError("Invalid gain request.")
            if not allowed:
                raise GainError("Sign in to Settings to change the gain, then reload this page.")
            if params.get("sdr_id") != source.getId():
                raise GainError("The receiver changed. Try again.")
            if not state["ready"]:
                raise GainError("The SDR is not running. Wait and try again.")
            if getattr(source, "_sweep_owner", None):
                raise GainError("Receiver Lab is measuring gain.")
            _apply(source, params)
            state = _state(source)
            _reply(client, state, allowed)
            _broadcast(source, state, client)
    except GainError as error:
        _reply(client, state, allowed, str(error))
    except Exception:
        _log.exception("gain request failed")
        _reply(client, state, allowed, "Could not change the gain. Check the server log.")


def _fleet_peer(client):
    """Only a direct TCP connection owned by the receiver's Fleet Unix account."""
    import pwd
    if not getattr(client.conn, "receiver_lab", False):
        return False
    try:
        sock = client.conn.handler.connection
        ip, port = sock.getpeername()[:2]
        local, server = sock.getsockname()[:2]
        if any(x not in ("127.0.0.1", "::ffff:127.0.0.1") for x in (ip, local)):
            return False
        uid = pwd.getpwnam("k2aam-fleet").pw_uid
        with open("/proc/net/tcp") as f:
            for line in f:
                fields = line.split()
                if (len(fields) >= 8 and fields[1:4] ==
                        ["0100007F:%04X" % port, "0100007F:%04X" % server, "01"]):
                    return int(fields[7]) == uid
    except (KeyError, OSError, ValueError, AttributeError):
        pass
    return False


def _alone(source, owner):
    from owrx.source import SdrClientClass
    users = source.getClients(SdrClientClass.USER)
    return owner in users and all(c is owner or getattr(c, "handler", None) is owner for c in users)


def end_sweep(client):
    with _lock:
        source = getattr(client, "_sweep_source", None)
        if source is None or getattr(source, "_sweep_owner", None) is not client:
            return False
        held = getattr(source, "_gain_override", None)
        valid = (held is not None and held is client._sweep_layer and _alone(source, client)
                 and client.sdr is source and _is_ready(source))
        release(source, client._sweep_layer, "end of Receiver Lab point")
        return valid


def sweep_join(source, joining):
    with _lock:
        owner = getattr(source, "_sweep_owner", None)
        if owner and joining is not owner and getattr(joining, "handler", None) is not owner:
            end_sweep(owner)


def handle_sweep(client, message):
    """One bounded trial. Never accept arbitrary gain messages via the lab handshake."""
    with _lock:
        result = {}
        try:
            if message["type"] == "lab_restore":
                if not end_sweep(client):
                    raise GainError("Trial interrupted. Check listeners and profile.")
            else:
                if not _fleet_peer(client):
                    raise GainError("Sweep requires the local k2aam-fleet agent.")
                source = client.sdr
                state = _state(source)
                if not state["supported"] or not state["ready"] or not state["rf_db"]:
                    raise GainError("Use a running RSPdx with antenna labels configured.")
                if state["held"] or not _alone(source, client):
                    raise GainError("Release temporary gain and close other listeners first.")
                props = source.getProps()
                if "rf_gain" not in props or state["agc"] or float(props["rf_gain"]) != state["if_reduction"]:
                    raise GainError("Set a valid fixed station IF reduction first.")
                p = message["params"]
                if p["profile"] != [source.getId(), props["profile_id"], props["center_freq"], props["samp_rate"],
                                    props["antenna"] if "antenna" in props else None]:
                    raise GainError("Active profile or antenna changed.")
                rf = _whole(p, "rf_step", 0, state["rf_max"])
                ig = _whole(p, "if_reduction", IF_MIN, IF_MAX)
                try:
                    _apply(source, dict(rf_step=rf, if_reduction=ig, agc=False))
                    client._sweep_source, client._sweep_layer = source, source._gain_override
                    source._sweep_owner = client
                    timer = threading.Timer(14, release, (source, client._sweep_layer, "Receiver Lab timeout"))
                    timer.daemon = True
                    timer.start()
                    if not _alone(source, client):
                        raise GainError("Listener joined.")
                except Exception:
                    release(source, getattr(source, "_gain_override", None), "trial failed")
                    raise
            result["ok"] = True
        except GainError as exc:
            result["error"] = str(exc)
        except Exception:
            _log.exception("Receiver Lab request failed")
            result["error"] = "Trial failed. Check receiver log."
        client.send({"type": "lab_ack", "value": result})
