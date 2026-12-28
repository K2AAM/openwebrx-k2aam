"""The RadioOps page's buttons, for the terminal. Started by fleet.sh with sudo."""
import json
import sys
import time
import urllib.error
import urllib.request

URL = "http://127.0.0.1:8099"


def call(path, names=None):
    try:
        with open("/var/lib/k2aam-fleet/token") as f:
            headers = {"X-K2AAM-Token": f.read(), "X-K2AAM-Fleet": "1"}
        body = None if names is None else json.dumps({"names": names}).encode()
        with urllib.request.urlopen(urllib.request.Request(URL + path, data=body, headers=headers), timeout=100) as reply:
            return json.load(reply)
    except urllib.error.HTTPError as e:
        sys.exit("STOPPED: " + json.load(e).get("error", str(e)))
    except OSError:
        sys.exit("STOPPED: the RadioOps page is not running. See: systemctl status k2aam-fleet")


def show(state):
    row = "%-16s %-14s %9s %5s %6s %7s  %s"
    print(row % ("RECEIVER", "STATE", "LISTENERS", "CPU", "DISK", "LINUX", "UPDATE"))
    for r in state["receivers"]:
        d = r.get("data")
        if not d:
            print(row % (r["name"], "offline" if r["checked"] else "not checked", "", "", "", "", r.get("error") or ""))
            continue
        word = "stopped" if d["service"] != "active" else "running" if d["web"] else "not answering"
        waiting = d.get("linux")
        note = "update available" if r["behind"] else "up to date"
        if d["update"]["state"] in ("failed", "interrupted"):
            note += ", last update failed: " + (d["update"]["error"] or d["update"]["state"])
        if d["reboot"]:
            note += ", wants a reboot"
        print(row % (r["name"], word, "-" if d["listeners"] is None else d["listeners"], "%d%%" % d["load"],
                     "%d%%" % d["disk"], "-" if waiting is None else waiting or "ok", note))


def sure(question):
    if not sys.stdin.isatty() or input(question + " [y/N] ").strip().lower() not in ("y", "yes"):
        sys.exit("Nothing was done.")


def follow():
    said = {}
    while True:
        job = call("/api/state")["job"]
        for item in job["items"]:
            line = {"updating": item["text"] or "Starting", "waiting": ""}.get(item["state"], item["state"] + ": " + item["text"])
            if line and said.get(item["name"]) != line:
                said[item["name"]] = line
                print("%s  %-16s %s" % (time.strftime("%H:%M:%S"), item["name"], line), flush=True)
        if not job["running"]:
            return 0 if all(i["state"] == "done" for i in job["items"]) else 1
        time.sleep(2)


def main():
    command, names = sys.argv[1], sys.argv[2:]
    state = call("/api/state")
    known = [r["name"] for r in state["receivers"]]
    wrong = [n for n in names if n not in known]
    if wrong:
        sys.exit("STOPPED: no receiver called %s. There are: %s" % (wrong[0], ", ".join(known)))
    if command == "status":
        call("/api/check", [])
        time.sleep(3)
        return show(call("/api/state"))
    if command in ("update", "linux"):
        names = names or known
        what = "Update " if command == "update" else "Install Linux updates on "
        sure(what + ", ".join(names) + "?" + (" Listeners drop briefly." if command == "update" else ""))
        call("/api/" + command, names)
        print("You can stop watching with Ctrl+C. The update goes on.")
        return follow()
    if len(names) != 1:
        sys.exit("STOPPED: name one receiver, for example: fleet.sh %s %s" % (command, known[0] if known else "NAME"))
    sure(("Restart OpenWebRX+ on " if command == "restart" else "Reboot the machine ") + names[0] + "?")
    call("/api/" + command, names)
    print("Restarted." if command == "restart" else "Rebooting. It should be back in a few minutes: fleet.sh status")


try:
    sys.exit(main())
except KeyboardInterrupt:
    print()
