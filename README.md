# K2AAM OpenWebRX+

Our version of [OpenWebRX+](https://github.com/luarvique/openwebrx), the software that puts a radio
on a web page. It runs the K2AAM and N2YQT receivers. Everything in OpenWebRX+ is still here, plus a
new control panel, better noise reduction, and a script that installs and updates the lot.

![The Console on a computer](contrib/images/console-desktop.jpg)

*Screenshots use simulated signals.*

**Jump to:** [Update](#update) · [Install](#install) · [I forgot how to...](#i-forgot-how-to) ·
[Weather fax](#weather-fax-reception-and-saving) · [What's included](#whats-included) · [More help](#more-help)

## Update

On the receiver, paste this one line. It is always the same line.

```bash
wget -qO k2aam-sdr-setup.sh https://raw.githubusercontent.com/K2AAM/openwebrx-k2aam/master/contrib/k2aam-sdr-setup.sh && bash k2aam-sdr-setup.sh
```

It asks for your password, takes a few minutes, and says **Done** at the end. Then reload the
receiver page in your browser with **Ctrl+Shift+R** (**Cmd+Shift+R** on a Mac).

Your settings, profiles, users and bookmarks are kept. If the new version does not start, the
script puts the old one back by itself.

**Several receivers?** [Fleet](contrib/fleet/README.md) puts them in one window on your phone or computer:
status, one-button updates, graphs, logs, terminals, alerts, backups, and which one hears best.

## Install

For a new machine with **Debian 13 or 12** (Ubuntu 24.04 and 22.04 also work) and an SDRplay radio.

1. **Get the SDRplay driver.** Download the Linux API installer from
   [sdrplay.com/downloads](https://www.sdrplay.com/downloads/) and leave it in your **Downloads**
   folder. SDRplay does not let anyone else hand it out, so the script cannot fetch it for you.
2. **Run the line from [Update](#update).** Use your normal user, not root. Answer SDRplay's license
   question when it comes up.
3. **Make yourself an admin login.** There is no default one:

   ```bash
   sudo openwebrx admin adduser admin
   ```

4. **Add the radio.** Open `http://<the receiver's address>:8073/settings`, log in, and add the
   SDRplay device and its profiles. Or [copy them from another receiver](#i-forgot-how-to).
   Change the magic key while you are there.
5. **Run the same line once more.** Now that the radio is set up, it adds the antenna buttons.

Stuck because `sudo` is missing? The script tells you what to type.

## I forgot how to...

| I want to... | Type this on the receiver |
| --- | --- |
| **Reset the admin password** | `sudo openwebrx admin resetpassword admin` |
| **Restart the receiver** | `sudo systemctl restart openwebrx` |
| **See what is installed, and if there is an update** | `~/openwebrx-k2aam/contrib/setup.sh status` |
| **See why it is not working** | `sudo journalctl -u openwebrx -n 50` |
| **Back up all settings** | `~/openwebrx-k2aam/contrib/setup.sh backup` |
| **Put a backup back** | `~/openwebrx-k2aam/contrib/setup.sh restore FILE` |
| **Copy profiles and plugins to another receiver** | `~/openwebrx-k2aam/contrib/copy-station.sh USER@OTHER-RECEIVER` |

A backup holds password hashes and the magic key, so keep it private. Copying to another receiver
**replaces** the radios set up there; the old settings are saved first, and the last line says where.

| On the web page | Where |
| --- | --- |
| **Rename the antenna buttons** | Settings → SDR devices and profiles → the RSPdx → *Antenna button labels*, for example `Loop, Longwire, Dummy load` |
| **Change the frequency step a profile starts with** | Settings → the profile → *Tuning step* |
| **Set the gain, or make the S-meter read right** | Follow [Gain and S-meter](contrib/GAIN-AND-S-METER.md) |
| **Go back to the original look** | More controls → *Use stock controls*, or choose another *Interface* in the receiver settings |
| **See new features after an update** | Reload with Ctrl+Shift+R |

## Weather fax reception and saving

The Fax decoder can display received marine weather charts live and save them on
the server. Saved charts appear in **Files** along with other background decoder
output; click a chart to download it.

### Unattended recording

1. Open **Settings → Background decoding**. Enable background decoding and
   check **Fax** in the enabled services list.
2. Enter the **Fax USB dial frequencies (kHz)** to monitor, separated by commas
   or spaces. For example, the supplied station bookmarks list Boston (NMF) at
   `4235, 6340.5, 9110, 12750` kHz USB. Start with one frequency in a profile
   that receives the station reliably. These are dial frequencies, not carrier
   frequencies; do not subtract 1.9 kHz again from the listed dial frequencies.
   The field accepts up to three decimal places (1 Hz precision). The service
   also honors any Fax frequencies already in a custom bandplan.
3. Select/keep running an SDR profile that covers the dial frequency and its
   USB passband. Background services must be enabled for that device/profile.
   Check **Settings** / the services status table for the FAX service and its
   frequency. No browser needs to be decoding the chart while the SDR runs.
4. Under **Settings → Demodulation and decoding → Fax transmissions**, the
   default 120 LPM, grayscale and minimum page length of 200 lines are a
   starting point for weather charts. Adjust the mode/page length if needed.

### Save a manually tuned fax

Enable **Save faxes decoded by receiver clients** under the Fax transmissions
settings. It is off by default because any receiver visitor could otherwise
generate files. With it enabled, tune a Fax bookmark and wait for a complete
page; the live canvas and click-to-download still work. If you enable both
background and client recording on the same frequency, duplicate captures are
possible.

### Storage and retention

A capture is published only once it reaches the configured minimum number of
received lines and the page ends (including a decoder shutdown or retuning).
It is cropped to the received length. PNG conversion uses the existing image
compression settings and ImageMagick; the BMP is kept if conversion fails.
Names follow the normal UTC date/time and frequency naming convention. A
frequency such as 6340.5 kHz is represented as 6340 in the filename, as with
other stored files; simultaneous names receive a numeric suffix.

The existing **Maximum number of files** setting applies across *all* saved
decoder files (default 20), not separately to fax. The Files gallery is public
where the receiver is public. As with other saved decoder output, the directory
is configured by `temporary_directory` in `openwebrx.conf` (default `/tmp`).
For retention across system reboots, use a dedicated writable persistent
directory there or download the charts before the system purges temporary
files. This setting also affects the other existing decoder files.

**Test on a receiver:** after enabling a single background channel, check that
it is listed in the services table, disconnect the browser, wait through a
transmission, then reopen Files and inspect the saved chart's dimensions and
content. Repeat with interactive recording enabled and with a mid-page retune.
The automated tests use synthetic BMP scanlines, not real RF.

## What's included

<img src="contrib/images/console-phone.jpg" alt="The Console on a phone" width="250" align="right">

**The Console**, a control panel for computers and phones

- **Favorites:** up to six one-press buttons. Add them with the ★ in *Bookmarks*.
- **Tuning:** + and − beside the frequency, or drag across the digits like a dial. A lock stops stray taps.
- **Band buttons** that return to where you last were, with the mode, filter and step you used.
- **Zero:** snaps onto the strongest signal nearby and tunes it exactly.
- **Decoders** in a tidy panel beside the waterfall, sorted by kind.
- **Record**, screenshots, tuning history, and links to share a frequency.
- **Night:** dim red and amber, for listening in the dark.

**Hearing better**

- **Noise reduction** that runs in your browser: Voice (a neural network for speech), Beacon (weak,
  steady carriers), Notch (whistles) and Peak (CW). Hold **A/B** to compare.
- **Noise blanker:** NB for clicks and power-line buzz, NB W for fast switching-supply noise.
- **Tone controls** in *Audio*.

**Seeing more**

- **S-meter** with a peak marker, and real S-units once it is
  [calibrated](htdocs/plugins/receiver/k2aam_scope/README.md#s-meter).
- **Waterfall averaging** and **peak hold**, to bring out weak signals and catch short ones.
- **Point at a signal** to see how strong and wide it is, and what it might be.
- **Labels that do not pile up**, and a button back to your signal when you scroll away.

**Finding things to hear**

- **Spots:** DX cluster, POTA and SOTA, in a list and on the waterfall.
- **Prop:** band conditions, beacons and a MUF map.

**For the station**

- **Antenna buttons** for the three ports of an RSPdx.
- **ALE:** a decoder, bank scanner and log for automatic link establishment signals.
- **One script** to install and update, with automatic fallback.

## More help

| Guide | For |
| --- | --- |
| [Setup](contrib/SETUP.md) | Every option of the install script, backups, copying a station |
| [Plugins](contrib/PLUGINS.md) | What each plugin does and how to turn it off |
| [Noise reduction](htdocs/plugins/receiver/k2aam_nr/README.md) | NR, Zero and the noise blanker in detail |
| [Fleet](contrib/fleet/README.md) | All receivers in one window: updates, graphs, logs, terminals, alerts, backups, comparing |
| [Gain and S-meter](contrib/GAIN-AND-S-METER.md) | Setting the RSPdx gain and calibrating S-units, step by step |
| [Meter and waterfall](htdocs/plugins/receiver/k2aam_scope/README.md) | Averaging, peak hold, signal details |
| [Antenna switcher](contrib/antenna/README.md) | Naming ports, and limiting who may switch |
| [ALE](contrib/ale/README.md) | The ALE decoder and scanner |
| [Moving a remote receiver](contrib/MIGRATE.md) | Replacing stock OpenWebRX+ without losing access |
| [Deploying by hand](contrib/DEPLOY.md) · [Roadmap](contrib/ROADMAP.md) | For whoever works on the code |

When a new OpenWebRX+ comes out, the script says so. It has to be merged here first
(`contrib/update-fork.sh`, K2AAM's job); after that, everyone runs the update line.

This is free software under the [AGPL v3](LICENSE.txt), like OpenWebRX and OpenWebRX+, which do most
of the work here. Thanks to their authors.

---

<details>
<summary><b>The original OpenWebRX+ and OpenWebRX documentation</b></summary>

OpenWebRX+
=========

This is the **improved version** of the OpenWebRX online SDR. The pre-built OpenWebRX+ packages are available from the [package repository](https://luarvique.github.io/ppa/). Pre-built disk images are available from the [Releases page](https://github.com/luarvique/openwebrx/releases). OpenWebRX+ [documentation](https://fms.komkon.org/OWRX/) draft is now available. News, support, and general discussion can be found in the [Telegram channel](https://t.me/openwebrx) and related [chat](https://t.me/openwebrx_chat). Features found in OpenWebRX+ that are not present in the original version:
* AIS, SSTV, FAX, FLEX, POCSAG, HFDL, VDL2, ADSB, ACARS, ISM, RDS, SAM, SITOR-B, RTTY, and CW decoders.
* DTMF, EEA, EIA, CCIR, and several ZVEY SELCALL decoders.
* Background SSTV and FAX decoding with received images browser.
* Built-in chat between receiver users.
* Built-in recorder for received audio.
* Built-in scanner over bookmarks.
* Ability for the admin to see user connections and ban abusive users.
* Adjustable noise filtering based on spectral subtraction.
* Adjustable tuning step.
* Automatically created bookmarks for shortwave broadcasts.
* Automatically created bookmarks for nearby HAM repeaters.
* Waterfall panning and zooming on touchscreen based devices.
* Bandpass control with the scroll wheel.
* Improved tuning in CW mode.
* More reliable SDRPlay devices operation.
* Map shows other public web SDRs from all around the world.
* Map shows shortwave broadcasters from all around the world.
* Map shows aircraft positions received over ADSB, VDL2, HFDL.
* Map shows nearby HAM repeaters.
* Better map information, with distances, APRS paths, weather, etc.
* Support for configurable session timeout, with a policy page.
* HTTPS protocol support (requires certificate).
* Foldable receiver panel with configurable opacity.
* Spectrum display.

Original OpenWebRX
=========

OpenWebRX is a multi-user SDR receiver software with a web interface.

![OpenWebRX](https://www.openwebrx.de/gfx/openwebrx-screenshot.png)

It has the following features:

- [csdr](https://github.com/jketterl/csdr) based demodulators (AM/FM/SSB/CW/BPSK31/BPSK63)
- filter passband can be set from GUI
- it extensively uses HTML5 features like WebSocket, Web Audio API, and Canvas
- it works in Google Chrome, Chromium and Mozilla Firefox
- supports a wide range of [SDR hardware](https://github.com/jketterl/openwebrx/wiki/Supported-Hardware#sdr-devices)
- Multiple SDR devices can be used simultaneously
- [digiham](https://github.com/jketterl/digiham) based demodularors (DMR, YSF, Pocsag, D-Star, NXDN)
- [wsjt-x](https://wsjt.sourceforge.io/) based demodulators (FT8, FT4, WSPR, JT65, JT9, FST4,
  FST4W)
- [direwolf](https://github.com/wb2osz/direwolf) based demodulation of APRS packets
- [JS8Call](http://js8call.com/) support
- [DRM](https://github.com/jketterl/openwebrx/wiki/DRM-demodulator-notes) support
- [FreeDV](https://github.com/jketterl/openwebrx/wiki/FreeDV-demodulator-notes) support
- M17 support based on [m17-cxx-demod](https://github.com/mobilinkd/m17-cxx-demod)

## Setup

The following methods of setting up a receiver are currently available:

- Raspberry Pi SD card images
- Debian repository
- Docker images
- Manual installation

Please checkout the [setup guide on the wiki](https://github.com/jketterl/openwebrx/wiki/Setup-Guide) for more details
on the respective methods.

## Community

If you have trouble setting up or configuring your receiver, you have some great idea you want to see implemented, or
you just generally want to have some OpenWebRX-related chat, come visit us over on
[our groups.io group](https://groups.io/g/openwebrx).

If you want to hang out, chat, or get in touch directly with the developers, receiver operators or users, feel free to
drop by in [our Discord server](https://discord.gg/gnE9hPz).

## Usage tips

You can zoom the waterfall display by the mouse wheel. You can also drag the waterfall to pan across it.

The filter envelope can be dragged at its ends and moved around to set the passband.

However, if you hold down the shift key, you can drag the center line (BFO) or the whole passband (PBS).

## Licensing

OpenWebRX is available under Affero GPL v3 license
([summary](https://tldrlegal.com/license/gnu-affero-general-public-license-v3-(agpl-3.0))).

OpenWebRX is also available under a commercial license on request. Please contact me at the address
*&lt;randras@sdr.hu&gt;* for licensing options. 

</details>
