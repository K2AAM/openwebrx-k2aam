#!/usr/bin/env bash
# Exercises contrib/setup.sh against stand-ins for the system commands (apt-get, dpkg-query,
# systemctl, curl, gpg, dpkg-buildpackage, sudo), in a throwaway copy of the repository.
# Nothing on the machine running the test is installed or changed.
#
#   contrib/tests/setup_test.sh
#
# It does not prove that the real package builds or that a real receiver starts.
set -uo pipefail

SRC=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
T=$(mktemp -d)
trap 'kill "$SERVER_PID" 2>/dev/null; rm -rf "$T"' EXIT
PASS=0; FAIL=0
ok()   { PASS=$((PASS + 1)); printf 'PASS  %s\n' "$1"; }
bad()  { FAIL=$((FAIL + 1)); printf 'FAIL  %s\n' "$1"; [ -n "${2:-}" ] && printf '      %s\n' "$2"; }
check() { if eval "$2"; then ok "$1"; else bad "$1" "$2"; fi; }
has()  { grep -qF -- "$2" "$T/out" && ok "$1" || bad "$1" "output lacks: $2"; }
lacks() { grep -qF -- "$2" "$T/out" && bad "$1" "output has: $2" || ok "$1"; }

# --- a small upstream ("GitHub") and a clone of it, holding the working tree under test ------------
git init -q --bare "$T/origin.git"
git clone -q "$T/origin.git" "$T/seed" 2>/dev/null
( cd "$SRC" && git ls-files -z contrib debian htdocs/plugins/receiver/init.js | tar --null -T - -cf - ) | tar -xf - -C "$T/seed"
cp "$SRC/contrib/setup.sh" "$T/seed/contrib/setup.sh"
mkdir -p "$T/seed/htdocs/plugins/receiver/k2aam_dock" "$T/seed/htdocs/plugins/receiver/k2aam_nr"
echo "// dock" > "$T/seed/htdocs/plugins/receiver/k2aam_dock/k2aam_dock.js"
echo "// nr" > "$T/seed/htdocs/plugins/receiver/k2aam_nr/k2aam_nr.js"
git -C "$T/seed" add -A >/dev/null
git -C "$T/seed" -c user.name=t -c user.email=t@t commit -q -m seed
git -C "$T/seed" push -q origin HEAD:master 2>/dev/null
git clone -q -b master "$T/origin.git" "$T/repo"
REPO=$T/repo
VERSION=$(sed -n '1s/^[^(]*(\([^)]*\)).*/\1/p' "$REPO/debian/changelog")

# --- fake system -------------------------------------------------------------------------------------
BIN=$T/bin; mkdir -p "$BIN" "$T/home" "$T/data" "$T/etc" "$T/pylib" "$T/state" "$T/apt" "$T/localbin" "$T/sdrplay"
: > "$T/db"; : > "$T/log"; : > "$T/broken"; : > "$T/held"
PORT=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
printf '[web]\nport = %s\n' "$PORT" > "$T/etc/openwebrx.conf"
mkdir -p "$T/www"; echo ok > "$T/www/index.html"
( cd "$T/www" && exec python3 -m http.server "$PORT" --bind 127.0.0.1 >/dev/null 2>&1 ) &
SERVER_PID=$!
printf 'ID=debian\nVERSION_CODENAME=trixie\nPRETTY_NAME="Debian GNU/Linux 13 (trixie)"\n' > "$T/os-release"

cat > "$BIN/dpkg-query" <<EOF
#!/bin/sh
# dpkg-query -W -f=FORMAT PACKAGE, answered from $T/db ("package version" per line)
pkg=""; fmt=""
for a in "\$@"; do case "\$a" in -W) ;; -f=*) fmt=\${a#-f=} ;; *) pkg=\$a ;; esac; done
ver=\$(awk -v p="\$pkg" '\$1==p {print \$2}' "$T/db" | tail -1)
[ -n "\$ver" ] || exit 1
case "\$fmt" in *Status*) printf installed ;; *) printf '%s' "\$ver" ;; esac
EOF
cat > "$BIN/apt-get" <<EOF
#!/bin/bash
echo "apt-get \$*" >> "$T/log"
[ -f "$T/apt-fails" ] && exit 100
case " \$* " in *" update "*) exit 0 ;; esac
if [ "\$1" = download ]; then
    # the stock package, as the repository would serve it
    root=\$(mktemp -d); mkdir -p "\$root/DEBIAN" "\$root/usr/lib/python3/dist-packages/htdocs/plugins/receiver"
    echo "// stock" > "\$root/usr/lib/python3/dist-packages/htdocs/plugins/receiver/init.js"; echo stock > "\$root/BUILD"
    printf 'Package: openwebrx\nVersion: %s\nArchitecture: all\nMaintainer: t\nDescription: t\n' "\${STOCK_VERSION:-$VERSION}" > "\$root/DEBIAN/control"
    /usr/bin/dpkg-deb --build "\$root" "./openwebrx_\${STOCK_VERSION:-$VERSION}_all.deb" >/dev/null
    exit 0
fi
for a in "\$@"; do
    case "\$a" in
        -*|install) ;;
        *.deb)
            ver=\$(/usr/bin/dpkg-deb -f "\$a" Version)
            sed -i '/^openwebrx /d' "$T/db"; echo "openwebrx \$ver" >> "$T/db"
            rm -rf "$T/pylib/htdocs"; mkdir -p "$T/unpack"; rm -rf "$T/unpack"/*
            /usr/bin/dpkg-deb -x "\$a" "$T/unpack"
            cp -r "$T/unpack/usr/lib/python3/dist-packages/htdocs" "$T/pylib/htdocs"
            cat "$T/unpack/BUILD" > "$T/running-build" ;;
        openwebrx)
            # stock package: no fork plugins
            sed -i '/^openwebrx /d' "$T/db"; echo "openwebrx \${STOCK_VERSION:-$VERSION}" >> "$T/db"
            mkdir -p "$T/pylib/htdocs/plugins/receiver"; echo "// stock" > "$T/pylib/htdocs/plugins/receiver/init.js"
            echo stock > "$T/running-build" ;;
        *)  sed -i "/^\$a /d" "$T/db"; echo "\$a 99.0" >> "$T/db" ;;
    esac
done
EOF
cat > "$BIN/apt-mark" <<EOF
#!/bin/sh
echo "apt-mark \$*" >> "$T/log"
case "\$1" in hold) echo held > "$T/held" ;; unhold) : > "$T/held" ;; esac
EOF
cat > "$BIN/systemctl" <<EOF
#!/bin/sh
echo "systemctl \$*" >> "$T/log"
case "\$1" in
    is-active)
        for a in "\$@"; do unit=\$a; done
        case "\$unit" in
            openwebrx) grep -qxF "\$(cat "$T/running-build" 2>/dev/null)" "$T/broken" && exit 3; [ -f "$T/stopped" ] && exit 3; exit 0 ;;
            sdrplay) [ -f "$T/sdrplay-running" ] && exit 0; exit 3 ;;
            *) exit 3 ;;
        esac ;;
    stop) touch "$T/stopped" ;;
    start|restart) rm -f "$T/stopped" ;;
esac
exit 0
EOF
cat > "$BIN/curl" <<EOF
#!/bin/sh
echo "curl \$*" >> "$T/log"
out=""; url=""
while [ \$# -gt 0 ]; do case "\$1" in -o) out=\$2; shift ;; -*) ;; *) url=\$1 ;; esac; shift; done
case "\$url" in
    *openwebrx-plus.gpg) echo KEY > "\$out" ;;
    *claude.ai/install.sh)
        [ -f "$T/claude-fails" ] && exit 22
        echo 'mkdir -p "\$HOME/.local/bin"; printf "#!/bin/sh\necho 9.9.9 (Claude Code)\n" > "\$HOME/.local/bin/claude"; chmod +x "\$HOME/.local/bin/claude"' ;;
    *) exit 22 ;;
esac
EOF
cat > "$BIN/gpg" <<'EOF'
#!/bin/sh
out=""; in=""
while [ $# -gt 0 ]; do case "$1" in -o) out=$2; shift ;; -*) ;; *) in=$1 ;; esac; shift; done
cp "$in" "$out"
EOF
cat > "$BIN/dpkg-buildpackage" <<EOF
#!/bin/bash
# Stand-in build: packs the plugins into a real .deb with the control fields the script reads.
[ -f "$T/build-fails" ] && { echo "boom"; exit 2; }
ver=\$(sed -n '1s/^[^(]*(\([^)]*\)).*/\1/p' debian/changelog)
root=\$(mktemp -d)
mkdir -p "\$root/DEBIAN" "\$root/usr/lib/python3/dist-packages"
cp -r htdocs "\$root/usr/lib/python3/dist-packages/htdocs"
cat htdocs/plugins/receiver/k2aam_dock/k2aam_dock.js > "\$root/BUILD"
printf 'Package: openwebrx\nVersion: %s\nArchitecture: all\nMaintainer: t\nDescription: t\nDepends: adduser, owrx-connector (>= 0.6.5), python3-csdr (>= %s)\nRecommends: python3-digiham (>= 0.6.11), direwolf (>= 1.4)\n' "\$ver" "\${CSDR_MIN:-0.18.45}" > "\$root/DEBIAN/control"
/usr/bin/dpkg-deb --build "\$root" "../openwebrx_\${ver}_all.deb" >/dev/null
EOF
cat > "$BIN/sudo" <<'EOF'
#!/bin/sh
[ "$1" = -v ] && exit 0
exec "$@"
EOF
cat > "$BIN/make" <<'EOF'
#!/bin/sh
dir=.; while [ $# -gt 0 ]; do case "$1" in -C) dir=$2; shift ;; esac; shift; done
printf '#!/bin/sh\necho owrx-ale test\n' > "$dir/owrx-ale"; chmod +x "$dir/owrx-ale"
EOF
chmod +x "$BIN"/*

run() {
    ( cd "$REPO" && env -i PATH="$BIN:/usr/sbin:/usr/bin:/sbin:/bin" HOME="$T/home" \
        OWRX_DATA_DIR="$T/data" OWRX_ETC_DIR="$T/etc" OWRX_PYLIB_DIR="$T/pylib" OWRX_ALE_BIN="$T/localbin/owrx-ale" \
        K2AAM_STATE_DIR="$T/state" K2AAM_CACHE_DIR="$T/cache" K2AAM_NOISE_DIR="$T/noise" \
        OWRX_PPA_KEY="$T/apt/key.gpg" OWRX_PPA_LIST="$T/apt/owrx.list" K2AAM_OS_RELEASE="$T/os-release" \
        K2AAM_SDRPLAY_LIB_DIRS="$T/sdrplay" K2AAM_LOCAL_BIN="$T/localbin" K2AAM_ALLOW_ROOT=1 K2AAM_HEALTH_SLEEP=0 \
        ${EXTRA_ENV:-} "$REPO/contrib/setup.sh" "$@" ) > "$T/out" 2>&1
    RC=$?
}
commit() {  # commit a change in the "GitHub" repository
    echo "// dock $1" > "$T/seed/htdocs/plugins/receiver/k2aam_dock/k2aam_dock.js"
    git -C "$T/seed" -c user.name=t -c user.email=t@t commit -q -am "$1" && git -C "$T/seed" push -q origin HEAD:master 2>/dev/null
}

echo "== 0. fresh machine, but the fork does not start: back to stock"
echo "// dock" > "$T/broken"; EXTRA_ENV="STOCK_VERSION=1.2.999"; run; EXTRA_ENV=""
check "exit 1" "[ $RC = 1 ]"
has "warns that stock is newer than the fork" "supporting libraries are from the newer release"
has "says it went back" "previous build was put back and is running"
check "stock is running again" "[ \"\$(cat '$T/running-build')\" = stock ] && ! [ -d '$T/pylib/htdocs/plugins/receiver/k2aam_dock' ]"
: > "$T/broken"; : > "$T/log"; rm -rf "$T/home/.local"

echo "== 1. fresh machine"
run
check "exit 0" "[ $RC = 0 ]"
[ $RC = 0 ] || sed 's/^/      | /' "$T/out"
check "repository list written for trixie" "grep -q 'ppa/trixie ./' '$T/apt/owrx.list'"
check "stock openwebrx was installed before the fork" "grep -q '^openwebrx ' '$T/db' && [ -f '$T/state/previous.deb' ]"
check "SoapySDRPlay3 module installed" "grep -q '^soapysdr-module-sdrplay3 ' '$T/db'"
check "fork plugins in place" "[ -f '$T/pylib/htdocs/plugins/receiver/k2aam_dock/k2aam_dock.js' ]"
check "package held" "[ \"\$(cat '$T/held')\" = held ]"
check "ALE decoder installed" "[ -x '$T/localbin/owrx-ale' ]"
check "build recorded" "grep -q '^$VERSION ' '$T/state/installed'"
check "service restarted" "grep -q 'systemctl restart openwebrx' '$T/log'"
check "Claude Code installed for the user" "[ -x '$T/home/.local/bin/claude' ]"
has "warns that the SDRplay API is missing" "SDRplay API is not installed"
has "says no SDR is set up yet" "no SDR is set up"
has "prompts for the admin user" "openwebrx admin adduser admin"
check "clone left clean" "[ -z \"\$(git -C '$REPO' status --porcelain)\" ]"

echo "== 2. run again, nothing changed"
: > "$T/log"; run
check "exit 0" "[ $RC = 0 ]"
has "nothing to build" "nothing to build"
check "no package install" "! grep -q 'apt-get install' '$T/log'"
check "no restart" "! grep -q 'systemctl restart' '$T/log'"
has "Claude Code reported, not reinstalled" "it updates itself"

echo "== 3. SDR configured, SDRplay API present"
printf '{"magic_key": "memagic", "sdrs": {"rspdx": {"type": "sdrplay"}, "rtl": {"type": "rtl_sdr"}}}\n' > "$T/data/settings.json"
touch "$T/sdrplay/libsdrplay_api.so.3.15" "$T/sdrplay-running"
run
check "exit 0" "[ $RC = 0 ]"
check "antenna config names the device" "python3 -c \"import json; d=json.load(open('$T/etc/antenna-switcher.json')); assert list(d['devices'])==['rspdx'] and len(d['devices']['rspdx']['antennas'])==3\""
lacks "no SDRplay warning now" "SDRplay API is not installed"
has "warns about the default magic key" "memagic"
echo '{"mine": true}' > "$T/etc/antenna-switcher.json"; run
check "existing antenna config left alone" "grep -q mine '$T/etc/antenna-switcher.json'"

echo "== 4. update from GitHub"
commit two; : > "$T/log"; run
check "exit 0" "[ $RC = 0 ]"
has "pulled" "pulled 1 commit"
check "new build running" "grep -q 'dock two' '$T/running-build'"
check "previous build kept for rollback" "[ -f '$T/state/previous.deb' ]"
check "restarted" "grep -q 'systemctl restart openwebrx' '$T/log'"

echo "== 5. a new build that does not start is rolled back"
commit three; echo "// dock three" > "$T/broken"; run
check "exit 1" "[ $RC = 1 ]"
has "says it rolled back" "previous build was put back and is running"
check "previous build running again" "grep -q 'dock two' '$T/running-build'"
check "still held" "[ \"\$(cat '$T/held')\" = held ]"
: > "$T/broken"; run
check "next run installs it once it is fixed" "[ $RC = 0 ] && grep -q 'dock three' '$T/running-build'"

echo "== 6. failures before anything is installed leave the receiver alone"
commit four; touch "$T/build-fails"; cp "$T/running-build" "$T/before"; : > "$T/log"; run
check "exit 1 on build failure" "[ $RC = 1 ]"
check "running build unchanged" "cmp -s '$T/running-build' '$T/before'"
check "no restart" "! grep -q 'systemctl restart' '$T/log'"
rm -f "$T/build-fails"; run
check "builds once the failure is gone" "[ $RC = 0 ] && grep -q 'dock four' '$T/running-build'"

echo "== 7. newer dependency needed"
commit five; EXTRA_ENV="CSDR_MIN=100.0" ; sed -i '/^python3-csdr /d' "$T/db"; echo "python3-csdr 0.18.45" >> "$T/db"; : > "$T/log"; run; EXTRA_ENV=""
check "exit 0" "[ $RC = 0 ]"
check "upgrades python3-csdr and libcsdr0 first" "grep -q 'apt-get install -y libcsdr0 python3-csdr' '$T/log'"

echo "== 8. local changes are built, not overwritten"
commit six
echo "// local edit" >> "$REPO/htdocs/plugins/receiver/k2aam_nr/k2aam_nr.js"; run
check "exit 0" "[ $RC = 0 ]"
has "does not pull over local changes" "not pulling"
check "local edit is in the installed plugin" "grep -q 'local edit' '$T/pylib/htdocs/plugins/receiver/k2aam_nr/k2aam_nr.js'"
check "local edit still in the clone" "grep -q 'local edit' '$REPO/htdocs/plugins/receiver/k2aam_nr/k2aam_nr.js'"
git -C "$REPO" checkout -q -- . ; run
check "pulls again once the clone is clean" "[ $RC = 0 ] && grep -q 'dock six' '$T/running-build'"

echo "== 9. station init.js override"
echo "// station list" > "$T/etc/k2aam-init.js"; run
check "override applied" "grep -q 'station list' '$T/pylib/htdocs/plugins/receiver/init.js'"
commit seven; run
check "override re-applied after an update" "[ $RC = 0 ] && grep -q 'station list' '$T/pylib/htdocs/plugins/receiver/init.js'"

echo "== 10. the script updates itself"
echo "# changed upstream" >> "$T/seed/contrib/setup.sh"; commit eight; run
check "exit 0" "[ $RC = 0 ]"
has "re-ran the new version" "starting the new version"
check "new build running" "grep -q 'dock eight' '$T/running-build'"

echo "== 11. backup and restore"
echo '[{"user": "admin"}]' > "$T/data/users.json"
run backup "$T/home/b.tgz"
check "backup written" "[ $RC = 0 ] && [ -s '$T/home/b.tgz' ]"
check "backup is private" "[ \"\$(stat -c %a '$T/home/b.tgz')\" = 600 ]"
echo '{}' > "$T/data/settings.json"; rm -f "$T/data/users.json"
run restore "$T/home/b.tgz"
check "restore brings settings back" "[ $RC = 0 ] && grep -q rspdx '$T/data/settings.json' && [ -f '$T/data/users.json' ]"
mkdir -p "$T/evil/etc"; echo x > "$T/evil/etc/passwd-x"; tar -czf "$T/home/evil.tgz" -C "$T/evil" etc
run restore "$T/home/evil.tgz"
check "restore refuses an archive with other paths" "[ $RC = 1 ]"
has "explains why" "refusing it"

echo "== 12. other cases"
run status
check "status exit 0" "[ $RC = 0 ]"
has "status names the fork" "(the fork)"
printf 'ID=fedora\nVERSION_CODENAME=\n' > "$T/os-release"; rm -f "$T/apt/owrx.list"; run
check "unsupported system stops" "[ $RC = 1 ]"
has "with an explanation" "OWRX_PPA_SUITE"
printf 'ID=linuxmint\nVERSION_CODENAME=wilma\nUBUNTU_CODENAME=noble\n' > "$T/os-release"; run
check "Linux Mint maps to its Ubuntu base" "[ $RC = 0 ] && grep -q 'ppa/noble ./' '$T/apt/owrx.list'"
printf 'ID=debian\nVERSION_CODENAME=trixie\n' > "$T/os-release"; rm -f "$T/apt/owrx.list"
rm -rf "$T/home/.local"; touch "$T/claude-fails"; run
check "a failed Claude Code install does not fail the run" "[ $RC = 0 ]"
has "but is reported" "Claude Code did not install"
run --no-claude --no-ale
lacks "--no-claude skips it" "Claude Code"
run --bogus
check "unknown option stops" "[ $RC = 1 ]"

echo
echo "$PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
