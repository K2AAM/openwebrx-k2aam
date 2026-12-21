# Setting up and updating a receiver

One script sets up a K2AAM OpenWebRX+ receiver on a fresh Debian install and updates one that is
already running. It is safe to run again at any time: it only does what is missing or out of date.

## A new receiver, in one file

1. Download the SDRplay API installer for Linux from <https://www.sdrplay.com/downloads/> and leave
   it in your Downloads folder.
2. As your normal user, not root:

   ```bash
   wget https://raw.githubusercontent.com/K2AAM/openwebrx-k2aam/master/contrib/k2aam-sdr-setup.sh
   bash k2aam-sdr-setup.sh
   ```

   No `wget`? `curl -fsSLO` with the same address does the same.

   It installs git, downloads the fork into `~/openwebrx-k2aam`, finds the SDRplay installer and
   runs `contrib/setup.sh`. You type your password and answer SDRplay's licence prompt.
3. Create the admin user: `sudo openwebrx admin adduser admin`.
4. Open `http://<the receiver>:8073/settings`, add the RSPdx as an SDRplay device with its
   profiles, and change the magic key.
5. Run `bash k2aam-sdr-setup.sh` again. It now writes the antenna switcher config for that SDR.

The script prints steps 3 to 5 as reminders when it finishes. To update later, run the same file
again, or `contrib/setup.sh` from the clone; they do the same thing.

On a Debian install where you set a root password, `sudo` is not there yet. The script stops and
prints the fix: as root run `apt install sudo && usermod -aG sudo YOURUSER`, then log out and back in.

## From an existing clone

```bash
cd ~/openwebrx-k2aam && contrib/setup.sh
```

Supported: Debian 13 and 12, Ubuntu 24.04 and 22.04 (amd64 or arm64). Linux Mint is mapped to the
Ubuntu release it is built on; that path is untested.

## What it does

1. Installs the build tools, adds the OpenWebRX+ package repository, and installs stock OpenWebRX+
   once so its connectors, `python3-csdr` and decoders are present.
2. Installs the SoapySDRPlay3 module and checks for the SDRplay API.
3. Pulls this fork from GitHub, builds its package, installs it and puts it on hold so
   `apt upgrade` cannot replace it. Dependencies the build needs in a newer version are upgraded first.
4. Builds and installs the ALE decoder (`/usr/local/bin/owrx-ale`).
5. Writes `/etc/openwebrx/antenna-switcher.json` for the RSPdx if there is none. See below.
6. Restarts OpenWebRX+ if anything changed and waits for the web page to answer.
7. Installs Claude Code for the user running the script, with Anthropic's installer.

Settings, profiles, users and bookmarks in `/var/lib/openwebrx` are not touched.

If a new build does not start, the previous build is installed again and the script stops with an
error. On the very first install the fallback is the stock package. A failed build changes nothing
on the receiver.

## The SDRplay API

Only SDRplay may distribute it, and its installer asks you to accept a licence, so the script does
not download it. Get the Linux installer from <https://www.sdrplay.com/downloads/>, then:

```bash
contrib/setup.sh --sdrplay-api ~/Downloads/SDRplay_RSP_API-Linux-<version>.run
```

You answer the installer's prompts yourself. Without the API everything else still installs, and the
script says so at the end.

## The antenna switcher

The config needs the OpenWebRX+ device ID of the RSPdx, which exists only once the SDR has been
added in the web settings (or a backup has been restored). Until then the script says so; run it
again afterwards. With exactly one SDRplay device it writes ports A, B and C with plain labels.
Edit the file to rename the buttons or drop a port. An existing file is never changed.

## Carrying settings over a reinstall

Only needed when the same SDR and profiles are coming back. On the old system, before wiping it:

```bash
contrib/setup.sh backup            # writes ~/owrx-backup-HOST-DATE.tgz
scp ~/owrx-backup-*.tgz you@another-box:      # copy it OFF the machine
```

The file holds settings, profiles, users, bookmarks and `/etc/openwebrx`. It contains password
hashes and the magic key, so treat it as private.

On the new system, set it up as above (steps 1 and 2), then:

```bash
cd ~/openwebrx-k2aam
contrib/setup.sh restore ~/owrx-backup-HOST-DATE.tgz
contrib/setup.sh                   # lines the antenna switcher up with the restored settings
```

`restore` refuses an archive that holds anything outside the OpenWebRX+ folders.

## Updating

```bash
cd ~/openwebrx-k2aam && contrib/setup.sh
```

That pulls the fork, rebuilds only if something changed, and restarts only if something was
installed. If the clone has local edits or unpushed commits it is not pulled; the script builds the
checkout as it is, which is what you want on the development box.

When upstream OpenWebRX+ has a new release, the script tells you. Taking it is two steps:

1. On the development box: `contrib/update-fork.sh`, test, then `contrib/update-fork.sh --finish`.
2. On every receiver: `contrib/setup.sh`.

## Options

| Option | Effect |
| --- | --- |
| `--no-ale` | Skip the ALE decoder |
| `--no-claude` | Skip Claude Code |
| `--noise-logger` | Also install the noise logger. Once installed it is updated on every run. It expects an SDR with the ID `rspdx` and profiles named `ham160m` to `ham10m` |
| `--sdrplay-api FILE` | Run the SDRplay API installer you downloaded |
| `--force` | Rebuild and reinstall even if nothing changed |
| `--no-pull` | Build the checkout as it is, without fetching |

`contrib/setup.sh status` is read-only and shows what is installed and what is newer.

## A different plugin list on one station

The package installs its own `plugins/receiver/init.js`. To keep a station-specific one, save it as
`/etc/openwebrx/k2aam-init.js`. The script copies it into place after every install.

## What it leaves to you

- Remote access (Tailscale, a Cloudflare tunnel) and anything else outside OpenWebRX+.
- Creating the first admin user (`sudo openwebrx admin adduser admin`) and adding the SDR, unless
  you restore a backup.
- Changing the magic key from the default `memagic`. The script warns while it is still the default.
- Signing in to Claude Code: run `claude` once. It needs a paid Claude plan or an API account.

## Tests

```bash
contrib/tests/setup_test.sh
```

Runs the script against stand-ins for `apt-get`, `systemctl`, `curl` and the package build, in a
throwaway copy of the repository: fresh install, repeat run, update, rollback, failed build, newer
dependencies, local edits, self-update, backup and restore. It does not build the real package or
start a real receiver.

## Copy profiles and plugins from one receiver to another

`contrib/copy-station.sh` makes another receiver's SDR profiles, antenna switcher buttons and plugin
list match the one it is run on. Run it on the receiver that has the profiles, and name the one to
copy to:

    bash contrib/copy-station.sh k2aam@100.92.112.108

It needs ssh from one to the other and sudo on both. The other receiver keeps its own name, location,
admin users, magic key and all other settings; its previous files are saved under
`/var/lib/k2aam-setup/station-before-<date>/`. Add `--bookmarks` to copy the bookmarks as well, or
`--dry-run` to see what would be sent. A radio serial number in the copied device is dropped, since it
belongs to the other radio.

