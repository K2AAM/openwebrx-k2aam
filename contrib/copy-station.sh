#!/usr/bin/env bash
# copy-station.sh: make another receiver's SDR profiles and plugins match this one.
#
# Run it ON the receiver that already has the profiles you want:
#
#     bash copy-station.sh k2aam@100.92.112.108
#
# It reads this receiver's settings and sends them to the other one over ssh.
#
# Copied:      the SDR devices with all their profiles, the antenna switcher
#              buttons, and the plugin list (init.js).
#              With --bookmarks, the bookmarks too.
#              Antenna button labels set in the other receiver's own SDR
#              settings are kept, since they describe its antennas.
# Not copied:  the receiver's name, location and callsign, the admin users and
#              passwords, the magic key, and every other setting. Those stay as
#              they are on the other receiver.
#
# The other receiver's old files are saved first, and the last line printed says
# where, so this can be undone.
#
# Options:  --bookmarks   also copy the bookmarks
#           --dry-run     show what would be sent and change nothing
set -euo pipefail

DATA=${OWRX_DATA_DIR:-/var/lib/openwebrx}
ETC=${OWRX_ETC_DIR:-/etc/openwebrx}
PYLIB=${OWRX_PYLIB_DIR:-/usr/lib/python3/dist-packages}
PLUGINS=$PYLIB/htdocs/plugins/receiver

say()  { printf '\n==> %s\n' "$*"; }
note() { printf '    %s\n' "$*"; }
stop() { printf '\nSTOPPED: %s\n' "$*" >&2; exit 1; }
as_root() { if [ "$(id -u)" = 0 ]; then "$@"; else sudo "$@"; fi; }

TARGET=""; BOOKMARKS=0; DRY=0
for arg in "$@"; do
    case $arg in
        --bookmarks) BOOKMARKS=1 ;;
        --dry-run) DRY=1 ;;
        -h|--help) sed -n '2,24p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        -*) stop "unknown option $arg" ;;
        *) [ -z "$TARGET" ] || stop "give one receiver to copy to, for example k2aam@100.92.112.108"; TARGET=$arg ;;
    esac
done
[ -n "$TARGET" ] || stop "say which receiver to copy to, for example:  bash $0 k2aam@100.92.112.108"
[ -f "$DATA/settings.json" ] || stop "$DATA/settings.json is not here. Run this on the receiver that HAS the profiles."

WORK=$(mktemp -d)
SOCK=$WORK/ssh
cleanup() {
    if [ -S "$SOCK" ]; then ssh -o ControlPath="$SOCK" -O exit "$TARGET" 2>/dev/null || true; fi
    rm -rf "$WORK"
}
trap cleanup EXIT
mkdir "$WORK/bundle"

say "Reading this receiver ($(hostname -s 2>/dev/null || echo here))"
as_root python3 - "$DATA/settings.json" "$WORK/bundle/sdrs.json" <<'PY' || stop "could not read the SDR devices from the settings"
import json, sys
settings = json.load(open(sys.argv[1]))
sdrs = settings.get("sdrs", {})
if not isinstance(sdrs, dict) or not sdrs:
    sys.exit("no SDR devices are set up on this receiver")
json.dump(sdrs, open(sys.argv[2], "w"), indent=2)
for key, dev in sdrs.items():
    profiles = dev.get("profiles", {}) if isinstance(dev, dict) else {}
    print("    %s (%s): %d profiles" % (dev.get("name", key), dev.get("type", "?"), len(profiles)))
PY
as_root chown "$(id -u)" "$WORK/bundle/sdrs.json"

if [ -f "$ETC/antenna-switcher.json" ]; then
    as_root cat "$ETC/antenna-switcher.json" > "$WORK/bundle/antenna-switcher.json"
    note "antenna switcher buttons"
fi
if [ -f "$PLUGINS/init.js" ]; then
    cat "$PLUGINS/init.js" > "$WORK/bundle/init.js"
    note "plugin list ($(grep -c . "$WORK/bundle/init.js") lines)"
else
    note "no plugin list here (init.js); the other receiver keeps its own"
fi
if [ "$BOOKMARKS" = 1 ]; then
    if [ -f "$DATA/bookmarks.json" ]; then
        as_root cat "$DATA/bookmarks.json" > "$WORK/bundle/bookmarks.json"
        note "bookmarks"
    else
        note "no bookmarks file here; skipping bookmarks"
    fi
fi

# The part that runs on the other receiver, as root.
cat > "$WORK/bundle/apply.py" <<'PY'
import json, os, shutil, subprocess, sys, time

bundle = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("OWRX_DATA_DIR", "/var/lib/openwebrx")
ETC = os.environ.get("OWRX_ETC_DIR", "/etc/openwebrx")
PYLIB = os.environ.get("OWRX_PYLIB_DIR", "/usr/lib/python3/dist-packages")
STATE = os.environ.get("K2AAM_STATE_DIR", "/var/lib/k2aam-setup")
SERVICE = os.environ.get("K2AAM_COPY_SERVICE", "1") == "1"
plugins = os.path.join(PYLIB, "htdocs/plugins/receiver")
settings_path = os.path.join(DATA, "settings.json")


def note(text):
    print("    " + text)


def service(action):
    if SERVICE:
        subprocess.run(["systemctl", action, "openwebrx"], check=False)


def put(src, dst, like=None):
    """Copy src over dst, keeping the owner and mode of the file it replaces (or of `like`)."""
    ref = dst if os.path.exists(dst) else like
    tmp = dst + ".new"
    shutil.copyfile(src, tmp)
    if ref and os.path.exists(ref):
        st = os.stat(ref)
        os.chown(tmp, st.st_uid, st.st_gid)
        os.chmod(tmp, st.st_mode & 0o777)
    else:
        os.chmod(tmp, 0o644)
    os.replace(tmp, dst)


if not os.path.isdir(plugins) and SERVICE:
    sys.exit("OpenWebRX+ is not installed on this receiver; run the setup script here first")
if not os.path.exists(settings_path):
    # a brand new install writes its settings on first change; start from empty
    settings = {}
else:
    settings = json.load(open(settings_path))

new_sdrs = json.load(open(os.path.join(bundle, "sdrs.json")))
for key, dev in new_sdrs.items():
    # A serial number belongs to the radio it was copied from. Without it the
    # driver takes the radio that is plugged in.
    if isinstance(dev, dict) and "serial" in str(dev.get("device", "")):
        note("%s: dropped the old radio's serial number (%s)" % (dev.get("name", key), dev["device"]))
        del dev["device"]

# Antenna button labels describe what is plugged into THIS receiver's ports, so keep the ones
# already set here when it is clear which device they belong to (one SDRplay on each side).
def sdrplay(devices):
    return [d for d in devices.values() if isinstance(d, dict) and d.get("type") == "sdrplay"]

mine, theirs = sdrplay(settings.get("sdrs", {})), sdrplay(new_sdrs)
kept_labels = False
if len(mine) == 1 and len(theirs) == 1 and str(mine[0].get("antenna_labels", "")).strip():
    theirs[0]["antenna_labels"] = mine[0]["antenna_labels"]
    kept_labels = True
    note("kept this receiver's own antenna button labels (%s)" % mine[0]["antenna_labels"])

backup = os.path.join(STATE, "station-before-" + time.strftime("%Y%m%d-%H%M%S"))
os.makedirs(backup, exist_ok=True)
os.chmod(backup, 0o700)
for path in (settings_path, os.path.join(ETC, "antenna-switcher.json"), os.path.join(ETC, "k2aam-init.js"),
             os.path.join(plugins, "init.js"), os.path.join(DATA, "bookmarks.json")):
    if os.path.exists(path):
        shutil.copy2(path, os.path.join(backup, os.path.basename(path)))

service("stop")
try:
    old = settings.get("sdrs", {})
    settings["sdrs"] = new_sdrs
    tmp = os.path.join(bundle, "settings.new.json")
    json.dump(settings, open(tmp, "w"), indent=4)
    put(tmp, settings_path, like=DATA)
    note("SDR devices: %d before, %d now, %d profiles" % (
        len(old), len(new_sdrs), sum(len(d.get("profiles", {})) for d in new_sdrs.values() if isinstance(d, dict))))

    src = os.path.join(bundle, "antenna-switcher.json")
    if os.path.exists(src):
        os.makedirs(ETC, exist_ok=True)
        put(src, os.path.join(ETC, "antenna-switcher.json"))
        note("antenna switcher buttons")
    elif os.path.exists(os.path.join(ETC, "antenna-switcher.json")):
        note("! the old antenna switcher file here points at a device that is gone; run the setup script again to rebuild it")
        os.remove(os.path.join(ETC, "antenna-switcher.json"))

    src = os.path.join(bundle, "init.js")
    if os.path.exists(src):
        os.makedirs(ETC, exist_ok=True)
        put(src, os.path.join(ETC, "k2aam-init.js"))      # the setup script re-applies this after updates
        if os.path.isdir(plugins):
            put(src, os.path.join(plugins, "init.js"))
        note("plugin list")

    src = os.path.join(bundle, "bookmarks.json")
    if os.path.exists(src):
        put(src, os.path.join(DATA, "bookmarks.json"), like=settings_path)
        note("bookmarks")
finally:
    service("start")

if SERVICE:
    time.sleep(float(os.environ.get("K2AAM_HEALTH_SLEEP", "5")))
    state = subprocess.run(["systemctl", "is-active", "openwebrx"], capture_output=True, text=True).stdout.strip()
    if state == "active":
        note("OpenWebRX+ restarted and is running")
    else:
        note("! OpenWebRX+ is '%s' after the restart; look at: journalctl -u openwebrx -n 40" % state)
print("    the files as they were before are in " + backup)
PY

if [ "$DRY" = 1 ]; then
    say "Dry run: nothing sent"
    note "would send to $TARGET: $(cd "$WORK/bundle" && rm -f apply.py && echo *)"
    exit 0
fi

tar -czf "$WORK/station.tgz" -C "$WORK/bundle" .
# shellcheck disable=SC2016  # expanded on the other receiver, not here
REMOTE='d=$(mktemp -d) && tar -xzf /tmp/k2aam-station.tgz -C "$d" && rm -f /tmp/k2aam-station.tgz && sudo python3 "$d/apply.py"; r=$?; sudo rm -rf "$d"; exit $r'

say "Sending to $TARGET"
if [ "${K2AAM_COPY_TRANSPORT:-ssh}" = local ]; then
    # test hook: apply on this machine instead of over ssh
    python3 "$WORK/bundle/apply.py"
else
    note "you may be asked for the other receiver's password, then for its sudo password"
    SSH=(-o ControlMaster=auto -o ControlPath="$SOCK" -o ControlPersist=120)
    scp -o LogLevel=ERROR "${SSH[@]}" "$WORK/station.tgz" "$TARGET:/tmp/k2aam-station.tgz" \
        || stop "could not copy to $TARGET over ssh (the reason is on the line above). Nothing was changed there."
    ssh -t "${SSH[@]}" "$TARGET" "$REMOTE" || stop "the other receiver reported a problem; read the lines above"
fi

say "Done"
note "refresh the other receiver's page (Ctrl+Shift+R) to see the new profiles and plugins"
