#!/bin/sh
# Merge a new upstream OpenWebRX+ release into the K2AAM fork and build the .deb.
#
#   contrib/update-fork.sh            merge the newest upstream release tag, build
#   contrib/update-fork.sh --tag X    merge a specific upstream tag
#   contrib/update-fork.sh --finish   after testing: fast-forward master, push, delete the merge branch
#
# Never installs anything and never pushes unless --finish is given. Run as your normal user.
set -eu

REPO=$(cd "$(dirname "$0")/.." && pwd)
UPSTREAM_URL=https://github.com/luarvique/openwebrx.git
cd "$REPO"

die() { echo "update-fork: $*" >&2; exit 1; }

TAG=""
FINISH=0
while [ $# -gt 0 ]; do
    case "$1" in
        --tag) TAG="$2"; shift 2 ;;
        --finish) FINISH=1; shift ;;
        -h|--help) sed -n '2,9p' "$0"; exit 0 ;;
        *) die "unknown option $1" ;;
    esac
done

# --- --finish: publish a tested merge -------------------------------------------------------------
if [ "$FINISH" = 1 ]; then
    BRANCH=$(git branch --list 'merge-upstream-*' --format='%(refname:short)' | sort -V | tail -1)
    [ -n "$BRANCH" ] || die "no merge-upstream-* branch to finish"
    git checkout -q master
    git merge --ff-only -q "$BRANCH"
    git push origin master
    git branch -d "$BRANCH"
    echo "master is now $(git log --oneline -1) and pushed. Other servers: run contrib/setup.sh (it pulls, builds, installs and restarts)."
    exit 0
fi

# --- preflight ----------------------------------------------------------------------------------------
[ -z "$(git status --porcelain --untracked-files=no)" ] || die "uncommitted changes in $REPO; commit or stash them first"
git remote | grep -qx upstream || git remote add upstream "$UPSTREAM_URL"
echo "Fetching upstream..."
# Tags only. Fetching upstream's branches would create upstream/master, and in a clone that tracks a
# single branch "git checkout master" would then quietly create a local master from UPSTREAM's code.
git fetch -q upstream --no-tags '+refs/tags/*:refs/tags/*'
# Ask for the fork's master by name, so this also works in a clone that tracks only one branch.
git fetch -q origin '+refs/heads/master:refs/remotes/origin/master' || die "could not fetch the fork's master from origin"

[ -n "$TAG" ] || TAG=$(git tag -l '[0-9]*.[0-9]*.[0-9]*' | sort -V | tail -1)
git rev-parse -q --verify "refs/tags/$TAG" >/dev/null || die "no upstream tag $TAG"

if git rev-parse -q --verify refs/heads/master >/dev/null; then
    # Decide before switching branches, so a wrong master never replaces the working tree.
    git merge-base --is-ancestor master origin/master || git merge-base --is-ancestor origin/master master \
        || die "the local master branch is not the fork's master (it has gone a different way from origin/master). Nothing was changed. If it holds no work of yours, fix it with: git branch -f master origin/master"
    git checkout -q master
else
    git checkout -q -b master --no-track origin/master
fi
if [ "$(git rev-list --count master..origin/master)" != 0 ]; then
    git merge --ff-only -q origin/master || die "local master and origin/master have diverged"
fi
[ -f contrib/update-fork.sh ] || die "master here has no contrib/ folder, so it is not the fork's master. Fix it with: git checkout -B master origin/master"
if git merge-base --is-ancestor "$TAG" master; then
    echo "Already up to date: upstream $TAG is merged into master ($(dpkg-parsechangelog -S Version))."
    exit 0
fi

BRANCH="merge-upstream-$TAG"
git rev-parse -q --verify "refs/heads/$BRANCH" >/dev/null && die "branch $BRANCH already exists (delete it or finish it)"
echo "Merging upstream $TAG into $BRANCH:"
git log --oneline --no-merges "master..$TAG" | sed 's/^/  /'
git checkout -q -b "$BRANCH"

# --- merge -------------------------------------------------------------------------------------------
git merge --no-commit --no-ff -q "$TAG" >/dev/null 2>&1 || true
OTHER=$(git diff --name-only --diff-filter=U | grep -vx debian/changelog || true)
if [ -n "$OTHER" ]; then
    git merge --abort
    git checkout -q master
    git branch -q -D "$BRANCH"
    echo
    echo "STOPPED: upstream $TAG conflicts with fork changes in:"
    echo "$OTHER" | sed 's/^/  /'
    echo "Nothing was changed (merge undone, master untouched). These need a hand merge."
    exit 2
fi

# debian/changelog: new fork entry, then upstream's new entries, then the fork's existing history.
OURS=$(mktemp); THEIRS=$(mktemp)
git show "master:debian/changelog" > "$OURS"
git show "$TAG:debian/changelog" > "$THEIRS"
MAINT=$(dpkg-parsechangelog -l "$OURS" -S Maintainer)
python3 - "$OURS" "$THEIRS" "$TAG" "$MAINT" "$(date -R)" > debian/changelog <<'EOF'
import re, sys
ours, theirs, tag, maint, date = sys.argv[1:]
def entries(path):
    text = open(path).read()
    parts = re.split(r'(?m)^(?=\S)', text)
    return [p for p in parts if p.strip()]
def ver(e):
    return re.match(r'\S+ \(([^)]+)\)', e).group(1)
mine = entries(ours)
have = {ver(e) for e in mine}
new_upstream = []
for e in entries(theirs):
    if ver(e) in have:
        break
    new_upstream.append(e)
head = (f"openwebrx ({tag}+k2aam1) bullseye jammy; urgency=low\n\n"
        f"  * K2AAM fork merged with upstream {tag}.\n\n"
        f" -- {maint}  {date}\n\n")
out = head + "".join(new_upstream) + "".join(mine)
sys.stdout.write(out)
EOF
rm -f "$OURS" "$THEIRS"
[ "$(dpkg-parsechangelog -S Version)" = "$TAG+k2aam1" ] || die "changelog rewrite failed"
git add debian/changelog
git commit -q -m "Merge upstream OpenWebRX+ $TAG; version $TAG+k2aam1"
echo "Committed $(git log --oneline -1)"

# --- build -------------------------------------------------------------------------------------------
OUT=$(cd "$REPO/.." && pwd)
LOG="$OUT/fork-build-$TAG.log"
echo "Building (log: $LOG)..."
dpkg-buildpackage -us -uc -b > "$LOG" 2>&1 || { tail -20 "$LOG"; die "build failed, see $LOG"; }
DEB="$OUT/openwebrx_${TAG}+k2aam1_all.deb"
[ -f "$DEB" ] || die "build finished but $DEB is missing"
CONTENTS=$(dpkg-deb -c "$DEB")
for p in k2aam_dock k2aam_nr; do
    echo "$CONTENTS" | grep "plugins/receiver/$p/" >/dev/null || die "built deb is missing plugin $p"
done

# --- dependencies the new package needs that are older here ----------------------------------------
NEED=""
for field in Depends Recommends; do
    dpkg-deb -f "$DEB" "$field" | tr ',' '\n' | grep '>=' | while read -r dep; do
        pkg=$(echo "$dep" | sed 's/ *(.*//; s/ *|.*//; s/:any//' | tr -d ' ')
        min=$(echo "$dep" | sed -n 's/.*>= *\([^)]*\)).*/\1/p')
        have=$(dpkg-query -W -f='${Version}' "$pkg" 2>/dev/null || true)
        if [ -z "$have" ]; then
            [ "$field" = Depends ] && echo "$pkg"
        elif ! dpkg --compare-versions "$have" ge "$min"; then
            echo "$pkg"
        fi
    done
done > "$OUT/.update-fork-deps"
NEED=$(sort -u "$OUT/.update-fork-deps" | tr '\n' ' ' | sed 's/ $//')
rm -f "$OUT/.update-fork-deps"
# libcsdr0 has to move with python3-csdr
case " $NEED " in *" python3-csdr "*) NEED="$NEED libcsdr0" ;; esac

echo
echo "Built $DEB"
echo
echo "Next steps:"
if [ -n "$NEED" ]; then
    echo "  1. sudo apt install $NEED   (newer dependencies; openwebrx stays held)"
else
    echo "  1. (no dependency upgrades needed)"
fi
echo "  2. sudo dpkg -i $DEB && sudo apt-mark hold openwebrx && sudo systemctl restart openwebrx"
echo "     (on optiplexsdr: sudo sh ~/src/install-fork.sh does step 2 and refreshes the fork guard copy)"
echo "  3. Check the receiver, then: $0 --finish   (fast-forward master + push)"
