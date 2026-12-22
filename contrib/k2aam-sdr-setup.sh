#!/usr/bin/env bash
# K2AAM OpenWebRX+ receiver: install everything, or update it. One file, run it again any time.
#
#   bash k2aam-sdr-setup.sh
#
#   wget https://raw.githubusercontent.com/K2AAM/openwebrx-k2aam/master/contrib/k2aam-sdr-setup.sh
#
# Before the first run on a new machine, download the SDRplay API installer for Linux from
# https://www.sdrplay.com/downloads/ and leave it in your Downloads folder. This script finds it.
#
# It fetches the K2AAM fork from GitHub into ~/openwebrx-k2aam and hands over to the fork's own
# contrib/setup.sh, which does the real work. Anything you add after the file name is passed on,
# for example:  bash k2aam-sdr-setup.sh --no-claude      (see contrib/SETUP.md for the options)
set -euo pipefail

REPO_URL=${K2AAM_REPO_URL:-https://github.com/K2AAM/openwebrx-k2aam.git}
DIR=${K2AAM_DIR:-$HOME/openwebrx-k2aam}
FALLBACK_BRANCH=setup-script   # used until contrib/setup.sh is on the main branch

stop() { printf '\nSTOPPED: %s\n' "$*" >&2; exit 1; }
say()  { printf '\n==> %s\n' "$*"; }

[ "$(id -u)" != 0 ] || [ "${K2AAM_ALLOW_ROOT:-0}" = 1 ] \
    || stop "run this as your normal user, without sudo. It asks for your password when it needs it."
command -v apt-get >/dev/null 2>&1 || stop "this needs Debian or Ubuntu."
if [ "$(id -u)" != 0 ]; then
    command -v sudo >/dev/null 2>&1 || stop "sudo is not installed. Type 'su -' and the root password, then run:
    apt install -y sudo && usermod -aG sudo $(id -un)
then log out, log back in, and run this script again."
    sudo -v || stop "this user is not allowed to use sudo. Type 'su -' and the root password, then run:
    usermod -aG sudo $(id -un)
then log out, log back in, and run this script again."
    as_root() { sudo "$@"; }
else
    as_root() { "$@"; }
fi

if ! command -v git >/dev/null 2>&1; then
    say "Installing git"
    as_root env DEBIAN_FRONTEND=noninteractive apt-get update -qq
    as_root env DEBIAN_FRONTEND=noninteractive apt-get install -y git
fi

say "Getting the K2AAM fork"
if [ -d "$DIR/.git" ]; then
    echo "    already in $DIR"
elif [ -e "$DIR" ]; then
    stop "$DIR exists but is not the fork. Move it out of the way and run this again."
else
    git clone -q "$REPO_URL" "$DIR" || stop "could not download the fork from GitHub. Check the internet connection and run this again."
    echo "    downloaded to $DIR"
fi
main=$(git -C "$DIR" symbolic-ref -q --short refs/remotes/origin/HEAD 2>/dev/null || echo origin/master); main=${main#origin/}
if [ ! -f "$DIR/contrib/setup.sh" ]; then
    if git -C "$DIR" fetch -q origin "$FALLBACK_BRANCH"; then
        git -C "$DIR" checkout -q -B "$FALLBACK_BRANCH" "origin/$FALLBACK_BRANCH" || true
    fi
elif [ "$(git -C "$DIR" rev-parse --abbrev-ref HEAD)" = "$FALLBACK_BRANCH" ] \
    && [ -z "$(git -C "$DIR" status --porcelain --untracked-files=no)" ] \
    && git -C "$DIR" fetch -q origin "$main" 2>/dev/null \
    && git -C "$DIR" cat-file -e "origin/$main:contrib/setup.sh" 2>/dev/null; then
    # the setup script has reached the main branch: follow that from now on
    git -C "$DIR" checkout -q -B "$main" "origin/$main"
    echo "    switched to the $main branch"
fi
# A test branch that has since been merged gets no more updates. If nothing would be lost, go back to
# the main branch. A branch with work of its own, here or on GitHub, is left alone.
branch=$(git -C "$DIR" rev-parse --abbrev-ref HEAD)
if [ "$branch" != "$main" ] && [ "$branch" != HEAD ] \
    && [ -z "$(git -C "$DIR" status --porcelain --untracked-files=no)" ] \
    && git -C "$DIR" fetch -q origin "$main" 2>/dev/null; then
    tip=$(git -C "$DIR" rev-parse FETCH_HEAD); merged=1
    git -C "$DIR" merge-base --is-ancestor HEAD "$tip" || merged=0
    if git -C "$DIR" fetch -q origin "$branch" 2>/dev/null; then
        git -C "$DIR" merge-base --is-ancestor FETCH_HEAD "$tip" || merged=0
    fi
    # local commits on the main branch would be lost too
    if git -C "$DIR" rev-parse -q --verify "refs/heads/$main" >/dev/null; then
        git -C "$DIR" merge-base --is-ancestor "$main" "$tip" || merged=0
    fi
    if [ "$merged" = 1 ]; then
        git -C "$DIR" checkout -q -B "$main" "$tip"
        echo "    $branch has been merged; switched to $main"
    else
        echo "    staying on the $branch branch, which is not merged into $main"
    fi
fi
[ -f "$DIR/contrib/setup.sh" ] || stop "the setup script is not in the fork yet. Ask K2AAM."

# Hand over the SDRplay API installer if it is not installed yet and one is lying around.
args=("$@")
have_api=0
for lib in /usr/local/lib/libsdrplay_api.so* /usr/lib/libsdrplay_api.so* /usr/lib/*/libsdrplay_api.so*; do
    if [ -e "$lib" ]; then have_api=1; break; fi
done
case " $* " in *" --sdrplay-api "*) have_api=1 ;; esac
if [ "$have_api" = 0 ]; then
    newest=""
    for f in "$HOME"/Downloads/SDRplay_RSP_API-Linux-*.run "$HOME"/SDRplay_RSP_API-Linux-*.run "$PWD"/SDRplay_RSP_API-Linux-*.run; do
        if [ -f "$f" ] && { [ -z "$newest" ] || [ "$f" -nt "$newest" ]; }; then newest=$f; fi
    done
    if [ -n "$newest" ]; then
        say "Found the SDRplay API installer: $newest"
        echo "    It will ask you to read and accept SDRplay's licence."
        args+=(--sdrplay-api "$newest")
    else
        say "No SDRplay API installer found"
        echo "    Everything else will be installed, but the RSPdx will not work until you download the"
        echo "    Linux API from https://www.sdrplay.com/downloads/ into Downloads and run this again."
    fi
fi

exec bash "$DIR/contrib/setup.sh" "${args[@]}"
