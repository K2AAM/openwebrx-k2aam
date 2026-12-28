"""Runs every minute on a receiver, as k2aam-fleet, to notice when the control machine falls silent.

RadioOps logs in here at least once a minute. When that stops for ten minutes while this machine's own
internet works, this sends the alert that RadioOps cannot send any more. It opens no port and connects to
nothing but the push services."""
import json
import os
import socket
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from push import Push    # noqa: E402

HOME = os.environ.get("K2AAM_GUARD_HOME", "/var/lib/k2aam-fleet/guard")


def read(name, default):
    try:
        with open(HOME + "/" + name) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def decide(state, now, seen, up, wait):
    """Changes state; returns "silent", "back" or None. up: this machine reaches the internet."""
    if not up:
        state["up"] = 0
        return None
    state["up"] = state.get("up") or now
    quiet = now - seen
    if state.get("told"):
        return "back" if quiet < 150 else None
    # our own line must have been good for a while: if it was down, RadioOps needs a moment to find us again
    return "silent" if quiet >= wait and now - state["up"] >= 300 else None


def online():
    for host in ("web.push.apple.com", "fcm.googleapis.com"):
        try:
            socket.create_connection((host, 443), timeout=8).close()
            return True
        except OSError:
            pass
    return False


def main():
    plan = read("plan.json", None)
    if not plan or not plan.get("devices"):
        return
    try:
        seen = os.path.getmtime(HOME + "/seen")
    except OSError:
        return
    state = read("state.json", {})
    before = dict(state)
    what = decide(state, time.time(), seen, online(), plan["wait"])
    if what:
        text = ("Has gone quiet since %s. It may be off or without internet. RadioOps does not watch the others meanwhile." % time.strftime("%H:%M", time.localtime(seen))
                if what == "silent" else "Is back.")
        push = Push(HOME)
        message = {"title": plan["name"], "body": text, "tag": plan["name"] + " offline"}
        errors = [push.one(device, message) for device in list(push.devices)]
        print("%s: %s %s" % (plan["name"], text, [e for e in errors if e]), flush=True)
        if any(e is None for e in errors):
            state["told"] = what == "silent"
    if state != before:
        with open(HOME + "/state.new", "w") as f:
            json.dump(state, f)
        os.replace(HOME + "/state.new", HOME + "/state.json")


if __name__ == "__main__":
    main()
