#!/usr/bin/env bash
# Set up a K2AAM OpenWebRX+ receiver from nothing, or bring an existing one up to date.
#
#   contrib/setup.sh                 install or update everything (safe to run again at any time)
#   contrib/setup.sh status          read-only: what is installed, what is newer
#   contrib/setup.sh backup [FILE]   save settings, profiles, users and bookmarks to one file
#   contrib/setup.sh restore FILE    put a backup back (run setup first, so the package exists)
#
# Options for install/update:
#   --no-ale             skip the ALE decoder
#   --no-claude          skip Claude Code
#   --noise-logger       also install the noise logger (it is updated automatically once installed)
#   --sdrplay-api FILE   run the SDRplay API installer you downloaded from sdrplay.com
#   --force              rebuild and reinstall even if nothing changed
#   --no-pull            build the checkout as it is; do not fetch from GitHub
#
# Run it as your normal user from a clone of the fork; it calls sudo where it needs to.
# What it does, in order:
#   1. build tools, the OpenWebRX+ package repository, stock OpenWebRX+ once (for its dependencies)
#   2. the SoapySDRPlay3 module; checks for the SDRplay API, which only SDRplay may distribute
#   3. pulls the fork from GitHub, builds its package, installs and holds it
#   4. ALE decoder, RSPdx antenna switcher config, noise logger (if asked for or already there)
#   5. restarts OpenWebRX+ and checks the web page answers; if a new build does not start, the
#      previous build is put back
#   6. Claude Code for this user
#
# Settings, profiles, users and bookmarks in /var/lib/openwebrx are never touched by install/update.
set -euo pipefail

DATA=${OWRX_DATA_DIR:-/var/lib/openwebrx}
ETC=${OWRX_ETC_DIR:-/etc/openwebrx}
PYLIB=${OWRX_PYLIB_DIR:-/usr/lib/python3/dist-packages}
ALE_BIN=${OWRX_ALE_BIN:-/usr/local/bin/owrx-ale}
STATE=${K2AAM_STATE_DIR:-/var/lib/k2aam-setup}
CACHE=${K2AAM_CACHE_DIR:-$HOME/.cache/k2aam-owrx}
NOISE_DATA=${K2AAM_NOISE_DIR:-/var/lib/k2aam-noise}
PPA_URL=https://luarvique.github.io/ppa
PPA_KEY=${OWRX_PPA_KEY:-/etc/apt/trusted.gpg.d/openwebrx-plus.gpg}
PPA_LIST=${OWRX_PPA_LIST:-/etc/apt/sources.list.d/openwebrx-plus.list}
OS_RELEASE=${K2AAM_OS_RELEASE:-/etc/os-release}
SDRPLAY_LIB_DIRS=${K2AAM_SDRPLAY_LIB_DIRS:-/usr/local/lib /usr/lib /usr/lib/*}
LOCAL_BIN=${K2AAM_LOCAL_BIN:-/usr/local/bin}
UPSTREAM_URL=https://github.com/luarvique/openwebrx.git
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
SELF=$REPO/contrib/setup.sh
PLUGINS=$PYLIB/htdocs/plugins/receiver
INIT_OVERRIDE=$ETC/k2aam-init.js

say()  { printf '\n==> %s\n' "$*"; }
note() { printf '    %s\n' "$*"; }
warn() { printf '    WARNING: %s\n' "$*"; WARNINGS+=("$*"); }
die()  { printf '\nSTOPPED: %s\n' "$*" >&2; exit 1; }
WARNINGS=()

if [ "$(id -u)" = 0 ]; then as_root() { "$@"; }; else as_root() { sudo "$@"; }; fi
apt_get() { as_root env DEBIAN_FRONTEND=noninteractive apt-get "$@"; }

# ---------------------------------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------------------------------
installed_version() { dpkg-query -W -f='${Version}' "$1" 2>/dev/null || true; }
is_installed()      { [ "$(dpkg-query -W -f='${db:Status-Status}' "$1" 2>/dev/null || true)" = installed ]; }
fork_is_installed() { [ -d "$PLUGINS/k2aam_dock" ]; }
fork_version()      { dpkg-parsechangelog -l "$REPO/debian/changelog" -S Version 2>/dev/null || sed -n '1s/^[^(]*(\([^)]*\)).*/\1/p' "$REPO/debian/changelog"; }
g()                 { git -C "$REPO" "$@"; }

web_port() {
    local port
    port=$(sed -n 's/^[[:space:]]*port[[:space:]]*=[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$ETC/openwebrx.conf" 2>/dev/null | head -1)
    echo "${port:-8073}"
}

# Wait for the web server to answer; OpenWebRX+ can take a while to start its SDRs.
healthy() {
    local port tries=${1:-45}
    port=$(web_port)
    for _ in $(seq 1 "$tries"); do
        if systemctl is-active --quiet openwebrx && python3 - "$port" <<'PY' 2>/dev/null
import ssl, sys, urllib.request
for scheme in ("http", "https"):
    try:
        context = ssl._create_unverified_context() if scheme == "https" else None
        with urllib.request.urlopen(f"{scheme}://127.0.0.1:{sys.argv[1]}/", timeout=5, context=context) as reply:
            if reply.status == 200:
                sys.exit(0)
    except Exception:
        pass
sys.exit(1)
PY
        then return 0; fi
        sleep "${K2AAM_HEALTH_SLEEP:-2}"
    done
    return 1
}

# Which folder of the OpenWebRX+ package repository matches this system.
ppa_suite() {
    [ -n "${OWRX_PPA_SUITE:-}" ] && { echo "$OWRX_PPA_SUITE"; return; }
    local id="" codename="" ubuntu=""
    if [ -r "$OS_RELEASE" ]; then
        # shellcheck disable=SC1090
        id=$(. "$OS_RELEASE" && echo "${ID:-}")
        # shellcheck disable=SC1090
        codename=$(. "$OS_RELEASE" && echo "${VERSION_CODENAME:-}")
        # shellcheck disable=SC1090
        ubuntu=$(. "$OS_RELEASE" && echo "${UBUNTU_CODENAME:-}")
    fi
    case "$id:$codename" in
        debian:trixie)   echo trixie ;;
        debian:bookworm) echo bookworm ;;
        ubuntu:noble)    echo noble ;;
        ubuntu:jammy)    echo ubuntu ;;
        *)  # Ubuntu derivatives such as Linux Mint name the Ubuntu release they are built on
            case "$ubuntu" in
                noble) echo noble ;;
                jammy) echo ubuntu ;;
                *) return 1 ;;
            esac ;;
    esac
}

sdrplay_api_present() {
    local dir
    # shellcheck disable=SC2086
    for dir in $SDRPLAY_LIB_DIRS; do
        if compgen -G "$dir/libsdrplay_api.so*" >/dev/null; then return 0; fi
    done
    return 1
}

# Newest upstream release tag, or nothing if GitHub cannot be reached.
upstream_latest() {
    git ls-remote --tags "$UPSTREAM_URL" 2>/dev/null | sed 's#.*refs/tags/##' \
        | grep -E '^[0-9]+\.[0-9]+\.[0-9]+$' | sort -V | tail -1 || true
}

# Packages the built .deb needs in a newer version than is installed (or that are missing).
needed_deps() {
    local deb=$1 field dep pkg min have
    {
        for field in Depends Recommends; do
            dpkg-deb -f "$deb" "$field" | tr ',' '\n' | while read -r dep; do
                case "$dep" in *">="*) ;; *) continue ;; esac
                pkg=$(printf '%s' "$dep" | sed 's/ *(.*//; s/ *|.*//; s/:any//' | tr -d ' ')
                min=$(printf '%s' "$dep" | sed -n 's/.*>= *\([^)]*\)).*/\1/p')
                have=$(installed_version "$pkg")
                if [ -z "$have" ]; then
                    if [ "$field" = Depends ]; then echo "$pkg"; fi
                elif ! dpkg --compare-versions "$have" ge "$min"; then
                    echo "$pkg"
                fi
            done
        done
    } | sort -u | {
        local list; list=$(cat)
        # libcsdr0 has to move with python3-csdr
        case " $(echo "$list" | tr '\n' ' ') " in *" python3-csdr "*) list=$(printf '%s\nlibcsdr0\n' "$list") ;; esac
        printf '%s\n' "$list" | sed '/^$/d' | sort -u
    }
}

# ---------------------------------------------------------------------------------------------------
# Steps
# ---------------------------------------------------------------------------------------------------
APT_UPDATED=0
apt_update_once() {
    [ "$APT_UPDATED" = 1 ] && return 0
    apt_get update -qq
    APT_UPDATED=1
}

step_base() {
    say "Build tools"
    # python3-numpy: the noise blanker (csdr/module/noiseblanker.py) is unavailable without it
    local want=(git curl ca-certificates gnupg build-essential debhelper dh-python python3-all python3-setuptools python3-numpy) missing=() p
    for p in "${want[@]}"; do is_installed "$p" || missing+=("$p"); done
    if [ ${#missing[@]} = 0 ]; then note "already installed"; return; fi
    note "installing: ${missing[*]}"
    apt_update_once
    apt_get install -y --no-install-recommends "${missing[@]}"
}

step_ppa() {
    say "OpenWebRX+ package repository"
    local suite
    suite=$(ppa_suite) || die "this system is not one the OpenWebRX+ repository has packages for (Debian 12 or 13, Ubuntu 22.04 or 24.04). To force a folder, set OWRX_PPA_SUITE=trixie (or bookworm, noble, ubuntu)"
    local line="deb [signed-by=$PPA_KEY] $PPA_URL/$suite ./"
    if [ -f "$PPA_LIST" ] && [ -f "$PPA_KEY" ] && grep -qxF "$line" "$PPA_LIST"; then
        note "already set up ($suite)"
        return
    fi
    local tmp; tmp=$(mktemp -d)
    curl -fsS "$PPA_URL/openwebrx-plus.gpg" -o "$tmp/key.asc" || { rm -rf "$tmp"; die "could not download the repository key from $PPA_URL"; }
    gpg --batch --yes --dearmor -o "$tmp/key.gpg" "$tmp/key.asc" || { rm -rf "$tmp"; die "the downloaded repository key is not a valid key"; }
    as_root install -m 644 "$tmp/key.gpg" "$PPA_KEY"
    printf '%s\n' "$line" > "$tmp/list"
    as_root install -m 644 "$tmp/list" "$PPA_LIST"
    rm -rf "$tmp"
    note "added $PPA_URL/$suite"
    APT_UPDATED=0
}

step_stock() {
    say "OpenWebRX+ dependencies"
    if is_installed openwebrx; then
        note "openwebrx $(installed_version openwebrx) is installed"
    else
        note "installing stock OpenWebRX+ once; it brings the connectors, csdr and the decoders"
        apt_update_once
        apt_get install -y openwebrx
        CHANGED=1
    fi
    if is_installed soapysdr-module-sdrplay3; then
        note "SoapySDRPlay3 module $(installed_version soapysdr-module-sdrplay3)"
    else
        note "installing the SoapySDRPlay3 module"
        apt_update_once
        apt_get install -y soapysdr-module-sdrplay3
        CHANGED=1
    fi
}

step_sdrplay_api() {
    say "SDRplay API"
    if sdrplay_api_present; then
        note "installed"
        if ! systemctl is-active --quiet sdrplay 2>/dev/null && ! pgrep -f sdrplay_apiService >/dev/null 2>&1; then
            warn "the SDRplay API is installed but its service is not running: sudo systemctl enable --now sdrplay"
        fi
        return
    fi
    if [ -n "$SDRPLAY_INSTALLER" ]; then
        [ -f "$SDRPLAY_INSTALLER" ] || die "no such file: $SDRPLAY_INSTALLER"
        note "running $SDRPLAY_INSTALLER; read and answer its licence prompts yourself"
        as_root sh "$SDRPLAY_INSTALLER"
        sdrplay_api_present || die "the SDRplay installer finished but the API library is still missing"
        note "installed"
        CHANGED=1
        return
    fi
    warn "the SDRplay API is not installed, so the RSPdx will not be found. Download the Linux installer from https://www.sdrplay.com/downloads/ and run:  $SELF --sdrplay-api ~/Downloads/SDRplay_RSP_API-Linux-<version>.run"
}

# Bring the checkout up to date. Re-runs this script if the pull changed it.
step_source() {
    say "Fork source"
    local branch ahead behind dirty
    branch=$(g rev-parse --abbrev-ref HEAD)
    note "$REPO on $branch at $(g rev-parse --short HEAD)"
    if [ "$PULL" = 0 ]; then note "not fetching (--no-pull)"; return; fi
    if [ "$branch" = HEAD ]; then note "detached checkout; building it as it is"; return; fi
    if ! g fetch -q origin "$branch" 2>/dev/null; then
        warn "could not fetch $branch from GitHub (no network, or the branch is not there); building the checkout as it is"
        return
    fi
    # Compare with what was just fetched, not with origin/$branch: a clone that only tracks one
    # branch (git clone --single-branch or --depth) has no origin/<other branch> to compare with.
    local tip; tip=$(g rev-parse FETCH_HEAD)
    dirty=$(g status --porcelain --untracked-files=no)
    ahead=$(g rev-list --count "$tip..HEAD")
    behind=$(g rev-list --count "HEAD..$tip")
    if [ "$behind" = 0 ]; then
        note "up to date with GitHub"
    elif [ -n "$dirty" ] || [ "$ahead" != 0 ]; then
        warn "GitHub has $behind newer commit(s), but this checkout has local changes or commits; not pulling. Building the checkout as it is"
    else
        local before; before=$(g rev-parse HEAD)
        g merge -q --ff-only "$tip"
        note "pulled $behind commit(s): now at $(g rev-parse --short HEAD)"
        if [ "${K2AAM_REEXEC:-0}" != 1 ] && ! g diff --quiet "$before" HEAD -- contrib/setup.sh; then
            note "this script changed; starting the new version"
            K2AAM_REEXEC=1 exec "$SELF" "${ORIGINAL_ARGS[@]}"
        fi
    fi
}

# Decide whether a build is needed, and build into the cache if so. Sets DEB (empty = nothing to do).
DEB=""
BUILD_KEY=""
step_build() {
    say "Fork package"
    local version commit dirty="" key have
    version=$(fork_version)
    commit=$(g rev-parse HEAD)
    [ -z "$(g status --porcelain --untracked-files=no)" ] || dirty="+local"
    key="$version $commit$dirty"
    BUILD_KEY=$key
    have=$(cat "$STATE/installed" 2>/dev/null || true)
    if [ "$FORCE" = 0 ] && [ -z "$dirty" ] && [ "$key" = "$have" ] && fork_is_installed \
        && [ "$(installed_version openwebrx)" = "$version" ]; then
        note "openwebrx $version (${commit:0:7}) is already installed; nothing to build"
        return
    fi
    note "building openwebrx $version from ${commit:0:7}${dirty:+ with local changes}"

    local build=$CACHE/build
    rm -rf "$build"
    mkdir -p "$build/src" "$CACHE/debs"
    # Copy the tracked files as they are in the working tree, so the clone stays clean.
    ( cd "$REPO" && git ls-files -z | while IFS= read -r -d '' f; do
          if [ -e "$f" ] || [ -L "$f" ]; then printf '%s\0' "$f"; fi
      done | tar --null -T - -cf - ) | tar -xf - -C "$build/src"
    ( cd "$build/src" && dpkg-buildpackage -us -uc -b ) > "$build/package.log" 2>&1 \
        || { tail -20 "$build/package.log"; die "the package build failed; full log: $build/package.log. Nothing on the receiver was changed"; }
    local built=$build/openwebrx_${version}_all.deb
    [ -f "$built" ] || die "the build finished but $built is missing; log: $build/package.log"
    local contents p
    contents=$(dpkg-deb -c "$built")
    printf '%s\n' "$contents" > "$build/contents.txt"
    for p in k2aam_dock k2aam_nr; do
        # No pipe here: with pipefail, grep -q leaving at the first match kills the writer and
        # the pipeline reports a failure even though the plugin was found.
        grep -q "plugins/receiver/$p/" <<<"$contents" \
            || die "the built package is missing the $p plugin; file list: $build/contents.txt"
    done
    DEB=$CACHE/debs/openwebrx_${version}_${commit:0:7}${dirty:+-local}.deb
    cp "$built" "$DEB"
    note "built $(basename "$DEB")"
    # keep the three newest builds
    # shellcheck disable=SC2012
    { ls -1t "$CACHE/debs"/openwebrx_*.deb 2>/dev/null || true; } | tail -n +4 | while IFS= read -r old; do rm -f "$old"; done

    if [ "$WITH_ALE" = 1 ]; then
        make -C "$build/src/contrib/ale/decoder" > "$build/ale.log" 2>&1 \
            || { tail -20 "$build/ale.log"; die "the ALE decoder build failed; log: $build/ale.log (or run again with --no-ale). Nothing on the receiver was changed"; }
        ALE_BUILT=$build/src/contrib/ale/decoder/owrx-ale
    fi
}

install_deb() {
    local deb=$1
    as_root apt-mark unhold openwebrx >/dev/null 2>&1 || true
    # --reinstall: a new build with the same version number is otherwise "already the newest version"
    apt_get install -y --reinstall --allow-downgrades --allow-change-held-packages "$deb"
    as_root apt-mark hold openwebrx >/dev/null
}

# Download the installed stock package as the thing to go back to. Best effort.
save_stock_package() {
    local scratch deb
    scratch=$(mktemp -d)
    chmod 755 "$scratch"
    if ! ( cd "$scratch" && apt-get download openwebrx >/dev/null 2>&1 ); then rm -rf "$scratch"; return 1; fi
    deb=""
    local candidate
    for candidate in "$scratch"/openwebrx_*.deb; do
        if [ -f "$candidate" ]; then deb=$candidate; break; fi
    done
    if [ -z "$deb" ] || [ "$(dpkg-deb -f "$deb" Version)" != "$(installed_version openwebrx)" ]; then rm -rf "$scratch"; return 1; fi
    as_root cp -f "$deb" "$STATE/previous.deb"
    rm -rf "$scratch"
    note "kept the stock package $(installed_version openwebrx) to fall back to"
}

INSTALLED_NEW=0
step_install() {
    [ -n "$DEB" ] || return 0
    say "Installing the fork"
    local need
    need=$(needed_deps "$DEB" | tr '\n' ' ')
    if [ -n "${need// /}" ]; then
        note "newer dependencies first: $need"
        apt_update_once
        # shellcheck disable=SC2086
        apt_get install -y $need
    fi
    as_root mkdir -p "$STATE"
    if [ -f "$STATE/current.deb" ]; then
        as_root cp -f "$STATE/current.deb" "$STATE/previous.deb"
        cat "$STATE/installed" 2>/dev/null | as_root tee "$STATE/previous" >/dev/null || true
    elif ! fork_is_installed; then
        # First install over stock OpenWebRX+: keep the stock package to fall back to.
        local stock base
        stock=$(installed_version openwebrx); base=$(fork_version); base=${base%%+*}
        if dpkg --compare-versions "$stock" gt "$base"; then
            warn "stock OpenWebRX+ here is $stock but the fork is based on $base, so the supporting libraries are from the newer release. Merge upstream into the fork soon (contrib/update-fork.sh)"
        fi
        save_stock_package || note "could not save the stock package; there will be no automatic fallback for this first install"
    fi
    install_deb "$DEB"
    as_root cp -f "$DEB" "$STATE/current.deb"
    printf '%s\n' "$BUILD_KEY" | as_root tee "$STATE/installed" >/dev/null
    note "installed and held: openwebrx $(installed_version openwebrx)"
    INSTALLED_NEW=1
    CHANGED=1
}

# The package ships its own init.js. A station that wants a different plugin list keeps its copy
# in /etc/openwebrx/k2aam-init.js, and it is put back after every install.
step_init_override() {
    [ -f "$INIT_OVERRIDE" ] || return 0
    [ -d "$PLUGINS" ] || return 0
    if cmp -s "$INIT_OVERRIDE" "$PLUGINS/init.js"; then return 0; fi
    say "Station plugin list"
    as_root install -m 644 "$INIT_OVERRIDE" "$PLUGINS/init.js"
    note "applied $INIT_OVERRIDE"
}

ALE_BUILT=""
step_ale() {
    [ "$WITH_ALE" = 1 ] || return 0
    say "ALE decoder"
    if [ -z "$ALE_BUILT" ]; then
        if [ -x "$ALE_BIN" ]; then note "installed ($ALE_BIN)"; else
            # the package was current, so nothing was built; build just the decoder
            local build=$CACHE/ale
            rm -rf "$build"; mkdir -p "$build"
            cp -r "$REPO/contrib/ale/decoder/." "$build/"
            make -C "$build" > "$build/build.log" 2>&1 || { tail -20 "$build/build.log"; warn "the ALE decoder did not build; log: $build/build.log"; return 0; }
            ALE_BUILT=$build/owrx-ale
        fi
    fi
    [ -n "$ALE_BUILT" ] || return 0
    if cmp -s "$ALE_BUILT" "$ALE_BIN" 2>/dev/null; then note "unchanged ($ALE_BIN)"; return 0; fi
    as_root install -m 755 "$ALE_BUILT" "$ALE_BIN"
    note "installed $ALE_BIN"
    CHANGED=1
}

# Write /etc/openwebrx/antenna-switcher.json for the SDRplay device, if there is exactly one and no
# config yet. An existing file is never changed.
step_antenna() {
    say "RSPdx antenna switcher"
    local config=$ETC/antenna-switcher.json
    if [ -f "$config" ]; then note "configured ($config); left as it is"; return 0; fi
    if [ ! -f "$DATA/settings.json" ]; then
        note "no SDR is set up in OpenWebRX+ yet. Add the RSPdx in the web settings (or restore a backup), then run this again"
        return 0
    fi
    local ids count
    ids=$(as_root python3 - "$DATA/settings.json" <<'PY' || true
import json, sys
try:
    sdrs = json.load(open(sys.argv[1])).get("sdrs", {})
except Exception:
    sdrs = {}
for key, value in sdrs.items():
    if isinstance(value, dict) and value.get("type") == "sdrplay":
        print(key)
PY
)
    count=$(printf '%s\n' "$ids" | sed '/^$/d' | wc -l)
    if [ "$count" = 0 ]; then
        note "no SDRplay device is set up in OpenWebRX+ yet. Add the RSPdx in the web settings (or restore a backup), then run this again"
        return 0
    fi
    if [ "$count" != 1 ]; then
        warn "more than one SDRplay device is set up ($(printf '%s' "$ids" | tr '\n' ' ')); write $config by hand, see contrib/antenna/README.md"
        return 0
    fi
    local tmp; tmp=$(mktemp)
    python3 - "$ids" > "$tmp" <<'PY'
import json, sys
config = {
    "access": "public",
    "devices": {
        sys.argv[1]: {
            "antennas": [
                {"value": "Antenna A", "label": "A"},
                {"value": "Antenna B", "label": "B"},
                {"value": "Antenna C", "label": "C"},
            ]
        }
    },
}
print(json.dumps(config, indent=2))
PY
    as_root mkdir -p "$ETC"
    as_root install -m 644 "$tmp" "$config"
    rm -f "$tmp"
    note "wrote $config for device \"$ids\" with ports A, B and C"
    note "edit it to rename the buttons or drop a port; changes apply without a restart"
}

step_noise() {
    local have=0
    if [ -x "$LOCAL_BIN/k2aam-noise-logger" ]; then have=1; fi
    [ "$WITH_NOISE" = 1 ] || [ "$have" = 1 ] || return 0
    say "Noise logger"
    local deps=(python3-numpy python3-websocket) missing=() p
    for p in "${deps[@]}"; do is_installed "$p" || missing+=("$p"); done
    if [ ${#missing[@]} != 0 ]; then apt_update_once; apt_get install -y "${missing[@]}"; fi
    if [ "$have" = 1 ] && cmp -s "$REPO/contrib/noise-logger/k2aam-noise-logger" "$LOCAL_BIN/k2aam-noise-logger" \
        && cmp -s "$REPO/contrib/noise-logger/k2aam-noise-logger.service" /etc/systemd/system/k2aam-noise-logger.service; then
        note "unchanged"
        return 0
    fi
    as_root sh "$REPO/contrib/noise-logger/install.sh" >/dev/null
    note "installed and running (journalctl -u k2aam-noise-logger -f)"
    if [ "$have" = 0 ]; then
        note "it uses the profiles that cover the ham bands; see contrib/noise-logger/README.md"
    fi
}

# The Fleet page's programs, on receivers that have them (contrib/fleet).
step_fleet() {
    local prefix=${K2AAM_FLEET_PREFIX:-/usr/local} f same=1
    [ -x "$prefix/sbin/k2aam-update" ] || return 0
    say "Fleet page"
    # Somebody may be trying a newer Fleet than this branch has. An update must not take it back.
    local mine theirs
    mine=$(cat "$REPO/contrib/fleet/VERSION" 2>/dev/null || echo 0); theirs=$(cat "$prefix/lib/k2aam-receiver/VERSION" 2>/dev/null || echo 0)
    if [ "$theirs" -gt "$mine" ]; then note "a newer version is installed; left alone"; return 0; fi
    cmp -s "$REPO/contrib/fleet/k2aam-update" "$prefix/sbin/k2aam-update" || same=0
    cmp -s "$REPO/contrib/fleet/k2aam-fleet-agent" "$prefix/bin/k2aam-fleet-agent" || same=0
    if [ -d "$prefix/lib/k2aam-fleet" ]; then cmp -s "$REPO/contrib/fleet/fleet.sh" "$prefix/lib/k2aam-fleet/kit/fleet/fleet.sh" || same=0; fi
    cmp -s "$REPO/contrib/fleet/VERSION" "$prefix/lib/k2aam-receiver/VERSION" || same=0
    cmp -s "$REPO/contrib/fleet/k2aam-backup" "$prefix/sbin/k2aam-backup" || same=0
    cmp -s "$REPO/contrib/noise-logger/k2aam-noise-logger" "$prefix/bin/k2aam-measure" || same=0
    if [ -d "$prefix/lib/k2aam-fleet" ]; then
        for f in "$REPO"/contrib/fleet/*.py "$REPO"/contrib/fleet/web/*.*; do
            cmp -s "$f" "$prefix/lib/k2aam-fleet/${f#"$REPO/contrib/fleet/"}" || same=0
        done
    fi
    if [ "$same" = 1 ]; then note "unchanged"; return 0; fi
    if as_root bash "$REPO/contrib/fleet/fleet.sh" _refresh; then note "updated"
    else warn "the Fleet page's programs could not be updated; run contrib/fleet/fleet.sh install or add again"; fi
}

step_restart() {
    say "OpenWebRX+ service"
    as_root systemctl enable openwebrx >/dev/null 2>&1 || true
    if [ "$CHANGED" = 1 ]; then
        as_root systemctl restart openwebrx
        note "restarted; waiting for the web page on port $(web_port)"
    elif systemctl is-active --quiet openwebrx; then
        if healthy 3; then note "running, web page answers on port $(web_port); nothing changed, not restarted"; return 0; fi
        note "running, but the web page does not answer yet; waiting"
    else
        as_root systemctl start openwebrx
        note "was not running; started"
    fi
    if healthy; then note "web page answers on port $(web_port)"; return 0; fi

    if [ "$INSTALLED_NEW" = 1 ] && [ -f "$STATE/previous.deb" ]; then
        note "the new build did not come up; putting the previous build back"
        install_deb "$STATE/previous.deb"
        as_root cp -f "$STATE/previous.deb" "$STATE/current.deb"
        if [ -s "$STATE/previous" ]; then as_root cp -f "$STATE/previous" "$STATE/installed"; else as_root rm -f "$STATE/installed"; fi
        step_init_override
        as_root systemctl restart openwebrx
        if healthy; then
            die "the new build did not start, so the previous build was put back and is running. See: sudo journalctl -u openwebrx -n 60 --no-pager"
        fi
        die "the new build did not start, and neither did the previous one. See: sudo journalctl -u openwebrx -n 60 --no-pager"
    fi
    die "OpenWebRX+ is not answering on port $(web_port). See: sudo journalctl -u openwebrx -n 60 --no-pager"
}

step_claude() {
    [ "$WITH_CLAUDE" = 1 ] || return 0
    say "Claude Code"
    local bin=""
    if command -v claude >/dev/null 2>&1; then bin=$(command -v claude)
    elif [ -x "$HOME/.local/bin/claude" ]; then bin=$HOME/.local/bin/claude; fi
    if [ -n "$bin" ]; then
        note "installed: $("$bin" --version 2>/dev/null | head -1) ($bin); it updates itself"
        return 0
    fi
    note "installing with Anthropic's installer (https://claude.ai/install.sh)"
    if curl -fsSL https://claude.ai/install.sh | bash >/dev/null 2>&1 && [ -x "$HOME/.local/bin/claude" ]; then
        note "installed: $("$HOME/.local/bin/claude" --version 2>/dev/null | head -1)"
        note "run 'claude' once to sign in (needs a paid Claude plan or an API account)"
        case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) note "open a new terminal first, or add ~/.local/bin to your PATH" ;; esac
    else
        warn "Claude Code did not install; see https://code.claude.com/docs/en/setup and run this again"
    fi
}

report_upstream() {
    local base latest
    base=$(fork_version); base=${base%%+*}
    latest=$(upstream_latest)
    if [ -z "$latest" ]; then note "upstream: could not check for a newer OpenWebRX+ release"; return 0; fi
    if dpkg --compare-versions "$latest" gt "$base"; then
        note "upstream OpenWebRX+ $latest is out; the fork is based on $base"
        note "to take it: on the development box run contrib/update-fork.sh, test, then contrib/update-fork.sh --finish"
        note "after that, run this script again on every receiver"
    else
        note "the fork is based on the newest upstream release ($base)"
    fi
}

report_settings() {
    [ -f "$DATA/settings.json" ] || { note "OpenWebRX+ has no settings yet: create the admin user with 'sudo openwebrx admin adduser admin', then set up the SDR at http://<this box>:$(web_port)/settings"; return 0; }
    local key
    key=$(as_root python3 - "$DATA/settings.json" <<'PY' 2>/dev/null || true
import json, sys
print(json.load(open(sys.argv[1])).get("magic_key", "memagic"))
PY
)
    if [ "$key" = memagic ]; then
        warn "the magic key is still the default 'memagic'; change it in Settings -> General before the receiver is public"
    fi
    if [ ! -s "$DATA/users.json" ] || [ "$(as_root cat "$DATA/users.json" 2>/dev/null | tr -d '[:space:]')" = "[]" ]; then
        note "no admin user yet: sudo openwebrx admin adduser admin"
    fi
}

# ---------------------------------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------------------------------
cmd_setup() {
    command -v apt-get >/dev/null 2>&1 || die "this needs a Debian or Ubuntu system (apt-get not found)"
    if [ "$(id -u)" = 0 ]; then
        # Claude Code and the build cache belong to a normal user, not to root.
        [ "${K2AAM_ALLOW_ROOT:-0}" = 1 ] || die "run this as your normal user, not with sudo; it asks for sudo itself"
    else
        command -v sudo >/dev/null 2>&1 || die "sudo is not installed. As root:  apt install sudo && usermod -aG sudo $(id -un)   then log out and back in"
        sudo -v || die "this user may not use sudo. As root:  usermod -aG sudo $(id -un)   then log out and back in"
    fi
    command -v git >/dev/null 2>&1 || die "git is not installed: sudo apt install git"
    g rev-parse --git-dir >/dev/null 2>&1 || die "$REPO is not a git clone of the fork"

    CHANGED=0
    step_source
    step_base
    step_ppa
    step_stock
    step_sdrplay_api
    step_build
    step_install
    step_init_override
    step_ale
    step_antenna
    step_noise
    step_restart
    step_fleet
    step_claude

    say "Done"
    note "openwebrx $(installed_version openwebrx), fork commit $(g rev-parse --short HEAD)"
    report_upstream
    report_settings
    if [ ${#WARNINGS[@]} != 0 ]; then
        say "Needs your attention"
        local w; for w in "${WARNINGS[@]}"; do note "- $w"; done
    fi
}

cmd_status() {
    say "This receiver"
    # shellcheck disable=SC1090
    note "system: $( (. "$OS_RELEASE" 2>/dev/null && echo "${PRETTY_NAME:-unknown}") || echo unknown)   repository folder: $(ppa_suite 2>/dev/null || echo unsupported)"
    local version; version=$(installed_version openwebrx)
    if [ -z "$version" ]; then note "openwebrx: not installed"
    else note "openwebrx: $version$(fork_is_installed && echo ' (the fork)' || echo ' (stock)')   service: $(systemctl is-active openwebrx 2>/dev/null || true)   port: $(web_port)"; fi
    note "installed build: $(cat "$STATE/installed" 2>/dev/null || echo 'not recorded by this script')"
    note "SDRplay API: $(sdrplay_api_present && echo installed || echo MISSING)   SoapySDRPlay3: $(installed_version soapysdr-module-sdrplay3 || true)"
    note "ALE decoder: $([ -x "$ALE_BIN" ] && echo "$ALE_BIN" || echo 'not installed')"
    note "antenna switcher: $([ -f "$ETC/antenna-switcher.json" ] && echo "$ETC/antenna-switcher.json" || echo 'no config')"
    note "noise logger: $([ -x "$LOCAL_BIN/k2aam-noise-logger" ] && echo "installed, $(systemctl is-active k2aam-noise-logger 2>/dev/null || true)" || echo 'not installed')"
    note "station init.js override: $([ -f "$INIT_OVERRIDE" ] && echo "$INIT_OVERRIDE" || echo none)"
    local claude=""
    if command -v claude >/dev/null 2>&1; then claude=$(command -v claude); elif [ -x "$HOME/.local/bin/claude" ]; then claude=$HOME/.local/bin/claude; fi
    note "Claude Code: $([ -n "$claude" ] && "$claude" --version 2>/dev/null | head -1 || echo 'not installed')"

    say "Fork source"
    if g rev-parse --git-dir >/dev/null 2>&1; then
        local branch; branch=$(g rev-parse --abbrev-ref HEAD)
        note "$REPO on $branch at $(g rev-parse --short HEAD), version $(fork_version)"
        [ -z "$(g status --porcelain --untracked-files=no)" ] || note "has local changes"
        if [ "$branch" != HEAD ] && g fetch -q origin "$branch" 2>/dev/null; then
            local tip; tip=$(g rev-parse FETCH_HEAD)
            note "GitHub: $(g rev-list --count "HEAD..$tip") newer commit(s), $(g rev-list --count "$tip..HEAD") local commit(s) not pushed"
        else
            note "GitHub: could not check (no network, or this branch is not on GitHub)"
        fi
    else
        note "$REPO is not a git clone"
    fi
    report_upstream
}

backup_members() {
    local path
    for path in "$DATA" "$ETC" "$NOISE_DATA"; do
        if as_root test -e "$path"; then printf '%s\n' "${path#/}"; fi
    done
}

cmd_backup() {
    local out=${1:-$HOME/owrx-backup-$(hostname -s 2>/dev/null || echo receiver)-$(date +%Y%m%d-%H%M).tgz}
    say "Backing up settings"
    local members; members=$(backup_members)
    [ -n "$members" ] || die "nothing to back up: neither $DATA nor $ETC exists"
    # shellcheck disable=SC2086
    as_root tar -czf - -C / $members > "$out" || { rm -f "$out"; die "the backup failed"; }
    chmod 600 "$out"
    note "saved $(printf '%s' "$members" | tr '\n' ' ')"
    note "to $out ($(du -h "$out" | cut -f1))"
    note "it holds password hashes and the magic key, so treat it as private"
    note "copy it OFF this machine before reinstalling, for example:  scp $out you@another-box:"
}

cmd_restore() {
    local file=${1:-}
    if [ -z "$file" ] || [ ! -f "$file" ]; then die "usage: $0 restore FILE"; fi
    is_installed openwebrx || die "openwebrx is not installed yet; run $0 first, then restore"
    say "Restoring $file"
    # Only the three folders a backup holds may come out of the archive.
    local allowed bad
    allowed="^(${DATA#/}|${ETC#/}|${NOISE_DATA#/})(/|\$)"
    bad=$(tar -tzf "$file" | grep -Ev "$allowed" || true)
    [ -z "$bad" ] || die "this archive holds files outside the OpenWebRX+ folders; refusing it: $(echo "$bad" | head -3 | tr '\n' ' ')"
    # grep reads to the end (no -q), so tar is never cut off and an unsafe path cannot slip through
    if tar -tzf "$file" | grep '\.\./' >/dev/null; then die "this archive holds unsafe paths; refusing it"; fi
    local owner
    owner=$(as_root stat -c '%U:%G' "$DATA" 2>/dev/null || echo openwebrx:openwebrx)
    as_root systemctl stop openwebrx || true
    as_root tar -xzf "$file" -C / --no-same-owner
    as_root chown -R "$owner" "$DATA"
    as_root systemctl start openwebrx
    note "restored; settings folder owned by $owner"
    if healthy; then note "web page answers on port $(web_port)"; else warn "OpenWebRX+ is not answering yet: sudo journalctl -u openwebrx -n 60 --no-pager"; fi
    note "now run $0 again, so the antenna switcher and the other parts line up with the restored settings"
}

# ---------------------------------------------------------------------------------------------------
ORIGINAL_ARGS=("$@")
COMMAND=setup
WITH_ALE=1
WITH_CLAUDE=1
WITH_NOISE=0
FORCE=0
PULL=1
SDRPLAY_INSTALLER=""
CHANGED=0
POSITIONAL=()
while [ $# -gt 0 ]; do
    case "$1" in
        status|backup|restore|setup) COMMAND=$1 ;;
        --no-ale) WITH_ALE=0 ;;
        --no-claude) WITH_CLAUDE=0 ;;
        --noise-logger) WITH_NOISE=1 ;;
        --force) FORCE=1 ;;
        --no-pull) PULL=0 ;;
        --sdrplay-api) [ $# -ge 2 ] || die "--sdrplay-api needs the installer file"; SDRPLAY_INSTALLER=$2; shift ;;
        -h|--help) sed -n '2,27p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        -*) die "unknown option $1 (see --help)" ;;
        *) POSITIONAL+=("$1") ;;
    esac
    shift
done

case "$COMMAND" in
    setup)   [ ${#POSITIONAL[@]} = 0 ] || die "unexpected argument: ${POSITIONAL[0]} (see --help)"; cmd_setup ;;
    status)  cmd_status ;;
    backup)  cmd_backup "${POSITIONAL[0]:-}" ;;
    restore) cmd_restore "${POSITIONAL[0]:-}" ;;
esac
