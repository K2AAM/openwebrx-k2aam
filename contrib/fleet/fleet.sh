#!/usr/bin/env bash
# fleet.sh: a page for the phone and the computer that shows all receivers and updates them.
#
#   fleet.sh install                    set this machine up as the control machine (once)
#   fleet.sh add NAME USER@HOST [URL]   add another receiver; asks for its password once
#   fleet.sh remove NAME                take a receiver off the page
#   fleet.sh allow LOGIN [LINUXUSER]    let another Tailscale login use the page. With LINUXUSER they
#                                       also get terminals, as that user and with its password
#   fleet.sh deny LOGIN                 take that back
#   fleet.sh list                       what is set up
#
#   fleet.sh status                     how the receivers are doing
#   fleet.sh update [NAME...]           update the receivers (all, or the ones named)
#   fleet.sh linux [NAME...]            install Linux updates on them
#   fleet.sh restart NAME               restart OpenWebRX+ there
#   fleet.sh reboot NAME                reboot that machine
#
#   fleet.sh uninstall                  remove everything this put on this machine
#
# URL is what the Listen button opens. Run it as your normal user. See contrib/fleet/README.md.
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
CONF=/etc/k2aam-fleet/config.json
FLEET_HOME=/var/lib/k2aam-fleet
APP=/usr/local/lib/k2aam-fleet
PORT=8443
say()  { printf '\n==> %s\n' "$*"; }
note() { printf '    %s\n' "$*"; }
stop() { printf '\nSTOPPED: %s\n' "$*" >&2; exit 1; }
as_root() { if [ "$(id -u)" = 0 ]; then "$@"; else sudo "$@"; fi; }
good_name() { [[ $1 =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,30}$ ]] || stop "use only letters, digits, dots and dashes in the name"; }

# config ACTION ARGS: every change to the config goes through here
config() {
    as_root python3 -I - "$CONF" "$@" <<'PY'
import json, os, sys
path, action, *args = sys.argv[1:]
try:
    conf = json.load(open(path))
except FileNotFoundError:
    conf = {"allow": [], "receivers": []}
if action == "add":
    name, host, url, ssh = args
    old = next((r for r in conf["receivers"] if r["name"] == name), None)
    new = {"name": name, "host": host, "url": url or (old or {}).get("url", ""), "ssh": ssh}
    if old: old.update(new)
    else: conf["receivers"].append(new)
elif action == "remove":
    if not any(r["name"] == args[0] for r in conf["receivers"]): sys.exit("no receiver called " + args[0])
    conf["receivers"] = [r for r in conf["receivers"] if r["name"] != args[0]]
elif action == "allow":
    login, user = args[0].lower(), args[1] if len(args) > 1 else ""
    if login not in conf["allow"]: conf["allow"].append(login)
    if user: conf.setdefault("users", {})[login] = user
elif action == "deny":
    conf["allow"] = [a for a in conf["allow"] if a != args[0].lower()]
    conf.get("users", {}).pop(args[0].lower(), None)
elif action == "owner":     # set up before there were terminals: the first login is who installed it
    if "users" not in conf: conf["users"] = {conf["allow"][0]: "*"} if conf["allow"] else {}
elif action == "list":
    users = {**conf.get("users", {})}
    for a in conf["allow"] or ["nobody yet"]:
        print("    %-32s %s" % (a, {"": "", "*": "with terminals"}.get(users.get(a, ""), "with terminals as " + users.get(a, ""))))
    print()
    for r in conf["receivers"]: print("    %-16s %-22s %s" % (r["name"], "this machine" if r["host"] == "local" else r["host"], r["url"]))
    sys.exit()
with open(path + ".new", "w") as f: json.dump(conf, f, indent=2)
os.chmod(path + ".new", 0o644)
os.replace(path + ".new", path)
PY
}

make_user() {
    id k2aam-fleet >/dev/null 2>&1 || useradd --system --home-dir "$FLEET_HOME" --shell /bin/sh --user-group k2aam-fleet
    install -d -m 750 -o k2aam-fleet -g k2aam-fleet "$FLEET_HOME"
    install -d -m 700 -o k2aam-fleet -g k2aam-fleet "$FLEET_HOME/.ssh"
}

# need MODULE PACKAGE ...: Python parts from the system. Without them only some pages miss something.
need() {
    local missing=()
    while [ $# -ge 2 ]; do
        /usr/bin/python3 -c "import $1" 2>/dev/null || missing+=("$2")
        shift 2
    done
    if [ ${#missing[@]} = 0 ]; then return 0; fi
    note "installing ${missing[*]}"
    DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=300 install -y -qq "${missing[@]}" >/dev/null 2>&1 \
        || note "could not install ${missing[*]}. Some pages will miss something until you do: sudo apt install ${missing[*]}"
}

# The part every receiver gets, as root: agent PROGRAM_OWNER [PUBLIC KEY]
receiver_part() {
    local owner=$1 key=${2:-} rule
    [ -n "$owner" ] && [ "$owner" != root ] && id "$owner" >/dev/null 2>&1 || stop "run this as the receiver's normal user"
    make_user
    install -m 755 "$HERE/k2aam-fleet-agent" /usr/local/bin/k2aam-fleet-agent
    install -m 755 "$HERE/k2aam-update" /usr/local/sbin/k2aam-update
    install -m 755 "$HERE/k2aam-backup" /usr/local/sbin/k2aam-backup
    # the noise logger's program also measures single frequencies; its hourly service is started from the page
    local noise=$HERE/../noise-logger
    [ -d "$noise" ] || noise=$HERE      # sent here by "fleet.sh add", all in one folder
    install -m 755 "$noise/k2aam-noise-logger" /usr/local/bin/k2aam-measure
    install -m 755 "$noise/k2aam-beacons" /usr/local/bin/k2aam-beacons
    install -d /usr/local/lib/k2aam-receiver
    install -m 644 "$HERE/VERSION" /usr/local/lib/k2aam-receiver/VERSION
    install -m 644 "$noise/k2aam-noise-logger.service" /usr/local/lib/k2aam-receiver/k2aam-noise-logger.service
    install -m 644 "$HERE/guard.py" "$HERE/push.py" /usr/local/lib/k2aam-receiver/
    need numpy python3-numpy websocket python3-websocket cryptography python3-cryptography
    local unit
    for unit in k2aam-update.service k2aam-linux-update.service k2aam-linux-check.service k2aam-linux-check.timer \
        k2aam-rollback.service k2aam-fleet-guard.service k2aam-fleet-guard.timer; do
        install -m 644 "$HERE/$unit" "/etc/systemd/system/$unit"
    done
    # OpenWebRX+ and its libraries come from their own repository and must match the fork, so a Linux
    # update leaves them alone. Updating the receiver brings newer ones when the fork needs them.
    {   cat /etc/apt/preferences 2>/dev/null || true
        # both, or apt swaps packages of one for the same version from the other
        printf '\nPackage: *\nPin: origin "%s"\nPin-Priority: 1\n' luarvique.github.io repo.openwebrx.de
    } > /etc/k2aam-linux.pref
    chmod 644 /etc/k2aam-linux.pref
    printf 'OWNER=%s\n' "$owner" > /etc/k2aam-update.conf
    chmod 644 /etc/k2aam-update.conf
    rule=$(mktemp)
    {   echo "# The K2AAM Fleet page may start updates, restart things, and save or restore the settings. Nothing else."
        echo "k2aam-fleet ALL=(root) NOPASSWD: /usr/bin/systemctl start --no-block k2aam-update.service, /usr/bin/systemctl start --no-block k2aam-linux-update.service, /usr/bin/systemctl restart openwebrx.service, /usr/bin/systemctl restart sdrplay.service, /usr/bin/systemctl restart cloudflared.service, /usr/bin/systemctl restart k2aam-noise-logger.service, /usr/bin/systemctl reboot, /usr/local/sbin/k2aam-backup make, /usr/local/sbin/k2aam-backup restore, /usr/local/sbin/k2aam-update noise-on, /usr/local/sbin/k2aam-update noise-off, /usr/bin/systemctl start --no-block k2aam-rollback.service"
    } > "$rule"
    visudo -cqf "$rule" || { rm -f "$rule"; stop "sudo did not accept the rule for the Fleet page"; }
    install -m 440 "$rule" /etc/sudoers.d/k2aam-fleet
    rm -f "$rule"
    if [ -n "$key" ]; then
        printf 'restrict,command="/usr/local/bin/k2aam-fleet-agent" %s\n' "$key" > "$FLEET_HOME/.ssh/authorized_keys"
        chown k2aam-fleet:k2aam-fleet "$FLEET_HOME/.ssh/authorized_keys"
        chmod 600 "$FLEET_HOME/.ssh/authorized_keys"
    fi
    # reading the logs
    if getent group systemd-journal >/dev/null; then usermod -aG systemd-journal k2aam-fleet; fi
    systemctl daemon-reload
    systemctl enable --now k2aam-linux-check.timer k2aam-fleet-guard.timer >/dev/null 2>&1 || true
    systemctl start --no-block k2aam-linux-check.service >/dev/null 2>&1 || true
}

app_part() {
    install -d "$APP/web/vendor" /etc/k2aam-fleet
    install -m 644 "$HERE"/*.py "$HERE/beacons.csv" "$APP/"
    install -m 644 "$HERE"/web/*.* "$APP/web/"
    install -m 644 "$HERE"/web/vendor/* "$APP/web/vendor/"
    # a copy of this script and what it sends, for adding receivers from the page
    if [ "$HERE" != "$APP/kit/fleet" ]; then
        rm -rf "$APP/kit"
        install -d "$APP/kit/fleet" "$APP/kit/noise-logger"
        install -m 644 "$HERE"/VERSION "$HERE"/fleet.sh "$HERE"/k2aam-* "$HERE"/guard.py "$HERE"/push.py "$APP/kit/fleet/"
        install -m 644 "$HERE"/../noise-logger/k2aam-* "$APP/kit/noise-logger/"
    fi
    # the Settings page changes the list of receivers and people
    chown k2aam-fleet:k2aam-fleet /etc/k2aam-fleet
    # terminals on this machine itself: its own host keys, taken from the disk
    local key
    for key in /etc/ssh/ssh_host_*_key.pub; do
        if [ -f "$key" ]; then echo "127.0.0.1 $(cut -d' ' -f1,2 "$key")"; fi
    done | bash "$HERE/fleet.sh" _known 127.0.0.1
    if [ -f "$CONF" ]; then config owner; fi
    install -m 644 "$HERE/k2aam-fleet.service" /etc/systemd/system/k2aam-fleet.service
    systemctl daemon-reload
}

cmd_install() {
    local name=${1:-$(hostname -s)} login dns
    good_name "$name"
    [ "$(id -u)" != 0 ] || stop "run this as your normal user, without sudo"
    command -v tailscale >/dev/null 2>&1 || stop "Tailscale is not installed here"
    read -r login dns < <(tailscale status --json 2>/dev/null | python3 -c '
import json, sys
s = json.load(sys.stdin); me = s["Self"]
print(s.get("User", {}).get(str(me["UserID"]), {}).get("LoginName", "-"), me["DNSName"].rstrip("."))') \
        || stop "Tailscale is not running or not signed in. Try: tailscale status"
    say "Installing the Fleet page on this machine (asks for your password)"
    as_root bash "$HERE/fleet.sh" _receiver "$(id -un)"
    as_root bash "$HERE/fleet.sh" _app
    as_root test -f "$FLEET_HOME/.ssh/id_ed25519" \
        || as_root runuser -u k2aam-fleet -- ssh-keygen -q -t ed25519 -N '' -C k2aam-fleet -f "$FLEET_HOME/.ssh/id_ed25519"
    config add "$name" local "" "$(id -un)@$dns"
    case $login in *@*) config allow "$login" "*" ;; *) note "Could not tell your Tailscale login. Add it with: $0 allow LOGIN" ;; esac
    as_root systemctl enable k2aam-fleet >/dev/null 2>&1
    as_root systemctl restart k2aam-fleet
    say "Putting it on your Tailscale network"
    note "If it prints a link, open it to turn on HTTPS. This is needed once."
    as_root tailscale serve --bg --https=$PORT http://127.0.0.1:8099 || stop "Tailscale did not accept it. Fix what it says above and run this again."
    say "Done"
    note "Open this on your phone and Mac, with Tailscale on:"
    note ""
    note "    https://$dns:$PORT"
    note ""
    note "iPhone: Share, then Add to Home Screen.   Mac, in Safari: File, then Add to Dock."
    note "Next, add the other receivers:  $0 add NAME USER@HOST"
}

cmd_add() {
    local name=${1:-} target=${2:-} url=${3:-} host key work remote
    [ -n "$name" ] && [ -n "$target" ] || stop "like this: $0 add websdrv2 user@host"
    good_name "$name"
    [[ $target == ?*@?* && $target != -* ]] || stop "give the receiver as USER@HOST"
    [ "${target%@*}" != root ] || stop "use the receiver's normal user, not root"
    case $url in ''|http://*|https://*) ;; *) stop "the address must start with http:// or https://" ;; esac
    host=${target##*@}
    [ -f "$CONF" ] || stop "run '$0 install' on this machine first"
    key=$(as_root cat "$FLEET_HOME/.ssh/id_ed25519.pub")
    work=$(mktemp -d)
    # shellcheck disable=SC2064
    trap "ssh -o ControlPath='$work/ssh' -O exit '$target' 2>/dev/null; rm -rf '$work'" EXIT
    local mux=(-o ControlPath="$work/ssh" -o ConnectTimeout=10)
    say "Connecting to $target (its password, if it asks)"
    ssh -M -f -N -o ControlPersist=yes "${mux[@]}" "$target" || stop "could not log in to $target"
    remote=$(ssh "${mux[@]}" "$target" 'mktemp -d')
    [[ $remote == /tmp/* ]] || stop "unexpected answer from $target"
    tar -cf - -C "$HERE/../noise-logger" k2aam-noise-logger k2aam-beacons k2aam-noise-logger.service -C "$HERE" VERSION fleet.sh k2aam-fleet-agent k2aam-update k2aam-backup guard.py push.py \
        k2aam-rollback.service k2aam-fleet-guard.service k2aam-fleet-guard.timer \
        k2aam-update.service k2aam-linux-update.service k2aam-linux-check.service k2aam-linux-check.timer \
        | ssh "${mux[@]}" "$target" "tar -xf - -C '$remote'"
    say "Setting up $name (its sudo password, if it asks)"
    ssh -t "${mux[@]}" "$target" "sudo bash '$remote/fleet.sh' _receiver \"\$(id -un)\" '$key'; code=\$?; rm -rf '$remote'; exit \$code" \
        || stop "could not set up $name"
    # The host key you just accepted for this machine is the one the page will insist on.
    { ssh-keygen -F "$host" 2>/dev/null || true; ssh-keygen -F "$host" -f /etc/ssh/ssh_known_hosts 2>/dev/null || true; } \
        | grep -v '^#' > "$work/known" || true
    [ -s "$work/known" ] || stop "$host is not in your known_hosts. Connect once with: ssh $target"
    as_root bash "$HERE/fleet.sh" _known "$host" < "$work/known"
    as_root runuser -u k2aam-fleet -- ssh -i "$FLEET_HOME/.ssh/id_ed25519" -o BatchMode=yes -o StrictHostKeyChecking=yes \
        -o UserKnownHostsFile="$FLEET_HOME/.ssh/known_hosts" "k2aam-fleet@$host" "/usr/local/bin/k2aam-fleet-agent status" >/dev/null </dev/null \
        || stop "$name is set up, but the page cannot log in to it as k2aam-fleet. If Tailscale SSH or AllowUsers is on there, allow that user"
    config add "$name" "$host" "$url" "$target"
    say "$name is on the page"
}

cmd_uninstall() {
    as_root systemctl disable --now k2aam-fleet k2aam-linux-check.timer k2aam-fleet-guard.timer 2>/dev/null || true
    as_root tailscale serve --https=$PORT off 2>/dev/null || true
    as_root rm -rf /etc/systemd/system/k2aam-fleet.service /etc/systemd/system/k2aam-update.service \
        /etc/systemd/system/k2aam-linux-{update.service,check.service,check.timer} /etc/systemd/system/k2aam-rollback.service \
        /etc/systemd/system/k2aam-fleet-guard.{service,timer} /etc/k2aam-linux.pref "$APP" /etc/k2aam-fleet \
        /usr/local/bin/k2aam-fleet-agent /usr/local/bin/k2aam-measure /usr/local/bin/k2aam-beacons /usr/local/sbin/k2aam-update /usr/local/sbin/k2aam-backup /usr/local/lib/k2aam-receiver /etc/sudoers.d/k2aam-fleet /etc/k2aam-update.conf /var/lib/k2aam-update
    if id k2aam-fleet >/dev/null 2>&1; then as_root userdel -r k2aam-fleet 2>/dev/null || true; fi
    as_root systemctl daemon-reload
    say "Removed from this machine"
}

command=${1:-help}; [ $# = 0 ] || shift
case $command in
    install) cmd_install "$@" ;;
    add) cmd_add "$@" ;;
    remove|deny) [ $# = 1 ] || stop "see $0 --help"; [ -f "$CONF" ] || stop "run '$0 install' first"; config "$command" "$1"; config list ;;
    allow)
        [ $# = 1 ] || [ $# = 2 ] || stop "like this: $0 allow somebody@example.com LINUXUSER"
        [ $# = 1 ] || [[ $2 =~ ^[a-z_][a-z0-9_-]{0,31}$ ]] && [ "${2:-}" != root ] || stop "that is not a normal Linux user name"
        [ -f "$CONF" ] || stop "run '$0 install' first"
        config allow "$@"; config list ;;
    list) [ -f "$CONF" ] || stop "run '$0 install' first"; config list ;;
    status|update|linux|restart|reboot)
        [ -f "$APP/cli.py" ] || stop "run this on the control machine, after '$0 install'"
        as_root python3 -I "$APP/cli.py" "$command" "$@" ;;
    uninstall) cmd_uninstall ;;
    _receiver) receiver_part "$@" ;;
    _app) app_part ;;
    _known)
        file=$FLEET_HOME/.ssh/known_hosts
        touch "$file"; ssh-keygen -R "$1" -f "$file" >/dev/null 2>&1 || true
        cat >> "$file"; rm -f "$file.old"; chown k2aam-fleet:k2aam-fleet "$file"; chmod 600 "$file" ;;
    _refresh)   # called by contrib/setup.sh after an update: bring what is installed here up to date
        # shellcheck disable=SC1091
        . /etc/k2aam-update.conf
        receiver_part "$OWNER"
        if [ -d "$APP" ]; then
            app_part
            systemctl try-restart k2aam-fleet
        fi ;;
    -h|--help|help) sed -n '2,21p' "$0" | sed 's/^# \{0,1\}//' ;;
    *) stop "unknown command $command (see $0 --help)" ;;
esac
