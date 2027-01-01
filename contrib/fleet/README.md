# RadioOps 2.0

[Receiver Lab pilot](RECEIVER-LAB.md) — compare gain settings, log quiet channels and check S-meter offsets.

All receivers in one window, on the phone and the computer: how they are doing, one button that updates
them all, graphs, logs, services, terminals, alerts, backups, and comparing how well they hear.

Previously called Fleet. Existing installations keep their URLs, service names,
SSH permissions, settings, passwords policy, update queue and backups. The regular
K2AAM updater installs the new UI and receiver agent; no new installation is required.

## Operations dashboard and weather fax

The Operations page shows fleet-wide health, listeners, update availability, receiver
profiles and resources, open issues, recent activity, and central fax counts. The
Weather fax page collects completed charts across receivers, filters by receiver,
station hint, USB dial frequency and capture source, and compares up to four selected
images side by side. Station hints are not chart recognition and comparison is manual;
it does not automatically score RF quality.

The existing restricted SSH agent retrieves the receiver's local Weather Fax v2
read-only API (including the local machine); public Listen URLs are not used. The
control machine checks every two minutes, with a bounded transfer batch (up to eight
new or retried images per receiver per poll, maximum 16 MiB per image). It walks older
pages in the background after collecting recent charts. Each receiver's capture ID
is imported only once; separate copies from different receivers are retained.
Offline receivers and older agents are shown as such, and already copied charts
remain available. The collection never starts a decoder, changes profiles or retunes
a receiver. It is suspended during a rolling update or when paused; turn off
**Collect weather faxes** under Settings to disable new collection.

Central copies are stored in `/var/lib/k2aam-fleet/radioops-faxes.sqlite3` with
independent retention: newest 3,000 charts, 90 days, 1 GiB of image payloads
(whichever limit is hit first). Metadata and temporary SQLite journal space are
additional. Retention continues while collection is paused. Removed receivers'
existing charts remain until they expire, and the current receiver archives are
never modified. Central fax images and metadata are available only to authorized
RadioOps users over the existing Tailscale path. The standard configuration backup
and mirror do not include this database; stop RadioOps before copying it, or use
SQLite's online backup mechanism.

Update the control machine and each receiver to enable collection. Older receivers
keep all existing management functionality; their fax status says to update once.

One machine, the **control machine**, runs the page and reaches the others over SSH. The page is only
on your Tailscale network, never on the internet.

## Set it up

You need Tailscale on every receiver, and on the phone and computer you will use.

1. **On the control machine**, as your normal user:

   ```bash
   cd ~/openwebrx-k2aam/contrib/fleet
   ./fleet.sh install optiplexsdr
   ```

   The first time, Tailscale may print a link for turning on HTTPS. Open it, and the script goes on.
   At the end it prints the address of the page.
2. **Add the other receivers**, on the page under **Settings**, or on the control machine. The address at the end is optional; the
   **Listen** button opens it.

   ```bash
   ./fleet.sh add websdrv2 user@100.x.y.z https://sdr.example.com
   ```

   It asks for that receiver's password this one time. Passwords are not stored.
3. **Open the page** with Tailscale on. On an iPhone, tap Share, then **Add to Home Screen**. On a Mac,
   in Safari, choose File, then **Add to Dock**.
4. **Let somebody else in** with the login they use for Tailscale, and their user name on the receivers if
   they should have terminals: `./fleet.sh allow ryan@example.com n2yqt`

`./fleet.sh list` shows what is set up. `remove NAME` and `deny LOGIN` take things off again.

## What the buttons do

- **Update** runs the same one-line update as always. It asks once more before it starts, and
  listeners drop briefly. Several receivers go **one at a time**, in the order of the list. If one fails, the rest are
  left alone. If one is offline, it is skipped. You can close the page meanwhile.
- **Update Linux** installs the system's own updates (Debian or Ubuntu), one machine at a time, and checks
  that the receiver still answers. It leaves OpenWebRX+ and its libraries alone, because those must match
  the fork; the normal update takes care of them. It does not move to a new Debian release or remove old
  packages. Each receiver looks for new Linux updates once a day.

**Open** a receiver for the rest:

- **Overview** has its radio (is it on USB, which profile is on), graphs of the last hour, day or week, and
  the buttons below.
- **Logs** follow along live. *Problems only* shows warnings and errors.
- **Services** shows what runs and what failed. OpenWebRX+, the SDRplay driver, the Cloudflare tunnel and
  the noise logger can be restarted there. Restarting the driver restarts the receiver too.
- **Update log** shows the last update that was started from the page.
- **Restart receiver** restarts OpenWebRX+ there, not the whole machine.
- **Reboot machine** is needed now and then to finish Linux updates; the page says when. Nobody can press
  a power button from here, so for a remote machine pick a moment when somebody could.

If a new version does not start, the receiver goes back to the one before by itself, as always. RadioOps also watches
each receiver after its update: ten minutes before the next one gets it, three after the last. If the receiver stops
answering or loses its radio in that time, the version before comes back, and the other receivers are spared.

**Previous version**, on a receiver's page, does the same by hand. Press it again to go forward. It changes the
receiver, not its settings, and the next **Update** brings the newest version again.

**Graphs** and **Logs** on the left do the same for all receivers together. Click a name to hide it.
The graphs start the day you install this, and go back a week.

## Alerts and repairs

Under **Alerts**, press **Turn on for this device**. On an iPhone this works from the Home Screen icon, not
in Safari. The messages go through Apple, Google or Mozilla, encrypted so that only your device can read them.

You hear about it when a receiver is offline for 3 minutes, does not answer or lost its radio for 2, runs hot
for 5 (90 °C, see **Settings**), when its disk is nearly full, a service fails, an update fails, or backups
have not worked for a day and a half. And again when it is over.

A receiver that hangs is restarted: first OpenWebRX+, and if that does not help, the SDRplay driver too. After
two tries for one problem, or four in six hours, RadioOps stops and tells you. It never starts a receiver that somebody
stopped on purpose. Turn this off per receiver under **Settings**.

**The control machine** is watched by the first two of the other receivers. If RadioOps has not logged in to them for ten
minutes, and their own internet works, they send the alert themselves. For that they hold a copy of the key
that sends alerts to your devices.

## Switching things off

**Settings** has a switch for each thing RadioOps does by itself, and **Pause all of it**. While it is paused, the page and
its buttons still work. To stop RadioOps altogether, on the control machine: `sudo systemctl disable --now k2aam-fleet`,
and `enable --now` to bring it back.

## Backups

Every receiver's settings, profiles, bookmarks, users and plugin list are copied to the control machine each
night after 3, if they changed. Open a receiver, then **Backups**, to download or restore one. A restore saves the
current settings first, and if the receiver does not start with the restored ones, they come back by themselves.
Remove a receiver and add a new machine under the same name, and its old backups are there to restore.

**Second copies** of all backups, the control machine's own included, go to the first two of the other receivers,
within the hour. If the control machine is lost: set up a new one with `./fleet.sh install` and the same name, add one
of those receivers again, and all backups come back by themselves within a couple of minutes.

## Radio

- **Compare** measures one frequency on all receivers at the same time. With the
  [S-meter calibrated](../GAIN-AND-S-METER.md) it shows dBm; without, compare *Above noise*.
- **Decodes** shows what all receivers decode, and which one hears the same transmissions stronger. It reads this
  from MQTT, so turn on MQTT reporting in each receiver's own settings. RadioOps finds the broker there, at the next backup.
- **Beacons** listens for radio beacons (190 to 535 kHz) on every receiver at the same moment, every two hours from
  8 PM to 6 AM, for the receivers you tick there. It lays the repetitions of each Morse ident on top of each other,
  so it hears beacons down in the noise, and names them from the
  [OurAirports](https://ourairports.com/data/) list. A beacon that is not on the list is not reported, and the list has
  some that are gone. At 8 in the morning you get a summary. It needs the receiver's location in its own settings, and a
  profile that covers the band: center 340 kHz, sample rate 1 MS/s, starting on a beacon in USB with 1000 Hz steps. On an
  RSPdx, tick *Enable HDR mode* in that profile, which also keeps AM stations out with a 500 kHz filter, and add the
  same setting, unticked, to the device, or HDR stays on in the other profiles.
- **Noise floor** measures the ham bands every hour once you press **Start measuring**, and shows new noise as
  a step. It uses the [noise logger](../noise-logger/README.md).
- **Listeners** shows which profiles and modes are popular, and when. It counts; it does not record who.

## Terminals

**Terminal** opens a real login on any receiver, in tabs. It asks for your own password on that machine,
every time, and works exactly like `ssh`. Leave the page or lock the phone and it stays open for 20
minutes. On a phone there are extra keys for Esc, Tab, Ctrl and the arrows.

The machine must accept passwords over SSH. If it only takes keys, you see "Permission denied (publickey)".

Updating the control machine restarts RadioOps, which closes open terminals.

## The same buttons from the command line

The same things, on the control machine:

```bash
./fleet.sh status            # all receivers at a glance
./fleet.sh update            # update them all, or: ./fleet.sh update websdrv2
./fleet.sh linux             # Linux updates on all, or on the ones you name
./fleet.sh restart websdrv2  # restart OpenWebRX+ there
./fleet.sh reboot websdrv2   # reboot that machine
```

It asks before it does anything, then shows the progress. Ctrl+C only stops watching.

## Who can do what

- People with a Linux user name may also change the settings, and download and restore backups.
- Tailscale tells the page who is asking. Only logins you allowed get an answer, and only connections that
  come through Tailscale do. OpenWebRX+ on the same machine is public, and cannot get in from there.
- Everybody you allow can read the logs. Terminals are only for those with a Linux user name (`allow LOGIN
  LINUXUSER`), and only as that user. RadioOps does not store passwords, and does not record what you type.
- The page logs in to receivers as the user `k2aam-fleet`, with a key that can only read the status
  and logs, start the two kinds of update, restart the four services above, reboot, measure, and save or
  restore the settings. It cannot open a shell.
- During a receiver update its own user may use `sudo` without a password. That permission is removed
  at the end, and expires after 90 minutes if the machine loses power.
- An update installs whatever is on the `master` branch of this repository. Whoever can push there
  controls the receivers, so use two-factor sign-in on GitHub.
- With Tailscale SSH turned on for a receiver, Tailscale decides who gets in, and it may not ask for a password.

## When something is wrong

| You see | Try |
| --- | --- |
| The page does not open | Is Tailscale on, on the phone too? On the control machine: `systemctl status k2aam-fleet` |
| "may not use this page" | `./fleet.sh allow LOGIN`, with the login shown in the message |
| No alerts on the iPhone | Open RadioOps from the Home Screen icon, then **Alerts**, **Send a test** |
| **Offline**, but the receiver is up | From the control machine: `ssh user@that-receiver`. If that works, `add` it again |
| "cannot log in to it as k2aam-fleet" when adding | If that receiver uses Tailscale SSH, or `AllowUsers` in its SSH settings, allow the user `k2aam-fleet` there |
| **Linux update failed**, "package system needs repair" | In a terminal on that machine: `sudo dpkg --configure -a` |
| "Update this receiver once" | It still has an older version of RadioOps. Press **Update** for it |
| **Update failed** | Press **Update log**. The reason is at the end |

`./fleet.sh uninstall` removes everything from the machine you run it on.

### Receiver health advisories

**Local changes** lists modified or missing packaged Python files under
`/usr/lib/python3/dist-packages/owrx/` using the installed openwebrx dpkg
manifest. Review these before updating, even when the version looks current.
This comparison excludes new files, settings, plugins outside that tree and
in-memory code. Missing inventory means the comparison is unavailable.
Receiver and bulk update confirmations warn about known differences.
The warning does not block updates or change automation.

**Off schedule** appears when a running SDR has listeners and its profile ID
differs from the current scheduler target. The schedule can be waiting on an
intentionally selected profile or a reconnected browser tab. Check Listeners,
close an unintended tab and allow a scheduler cycle and a status refresh.
RadioOps never disconnects anyone or changes profiles in response. The check
needs the updated status endpoint and agent. Older receivers without profile
IDs cannot report this condition. Neither advisory triggers automatic repair.

### Weather fax diagnostics

Open **Weather fax** and select **Inspect** on an archive card or in the comparison dialog.
The original download is unchanged. The browser estimates horizontal drift by tracking
a dark frame rule across the page, including lines that wrap across the left edge.
**Straighten** offsets successive lines. Check the result visually, especially when the
map has no straight frame. You can enter a bottom shift in pixels or reset to **Original**.
**Reduce speckle** applies light horizontal smoothing and can soften fine text.
**Save preview** exports a separate PNG. These display adjustments never feed the decoder
or fill in missing rows. The variation graph shows absolute differences between adjacent
pixels along the scan, not received RF power or SNR.

- **Scanned** uses stored rows and LPM. **Elapsed** runs from the first image header
  through conversion to archiving. Their difference is not a dropped-sample counter.
- **Typical** uses the median height of up to 20 earlier end-marker pages on the same
  site, SDR label, source, station, dial, width, IOC and LPM. It requires at least five
  pages and 80% within 10% of the median. Below 80% of that median triggers a short-page
  advisory. Broadcast products can legitimately vary in size.
- **Interrupted** means the parser ended with an open page. A second interrupted
  frequency on the same site, SDR label and profile archived within five seconds is
  flagged even across pages and filters. This is a timing correlation only.
- **Length limit** means the decoder hit its configured page length. **End marker**
  reports a decoder marker and does not certify image quality or a complete broadcast.

For future incidents, correlate the save time with the receiver journal. Search for
`Weather fax stop` (scheduled service teardown), `Scheduled fax decoder` and
`Archived weather fax`. A sudden process exit may leave no teardown record.
The new messages require the receiver code. Historical analysis only needs archived
metadata on the RadioOps host.

On receivers running the diagnostics build, look immediately before a teardown
for `Profile request`. It records the SDR, current and requested profile IDs,
target center and sample rate before activation. An entry describes a request,
not proof of a successful retune. Scheduler and ALE resume requests are labeled
by the server. Labels beginning with `client:` come from a fixed list of
WebSocket handshake hints. They cannot identify a person or distinguish a
manual choice from a script in the same browser. Older measurement helpers
may all report `noise-logger`. No listener IP, cookie or key is logged here.
