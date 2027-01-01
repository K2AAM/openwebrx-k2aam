# Receiver Lab pilot

Open **Radio → Receiver Lab** with a RadioOps account that has terminal access.
No Codex service, new port or extra SSH permission is needed. Each measurement
uses a temporary local OpenWebRX client with its own AM demodulator. It consumes
a client slot and CPU for several seconds. Only **Gain sweep** temporarily changes gain. No operation selects a profile,
changes antennas or sends rig commands. The receiver must have one running SDR. Test one site first.

## Install from a clean checkout

This pilot is based on RadioOps 2.0 on master. Do not replace a newer RadioOps
installation or a checkout with local changes. The update can restart services.
Pick an idle period. On the control host and the receiver being tested, run
the normal setup from the test branch. If they are the same machine, run once.

```sh
cd ~/openwebrx-k2aam
git status --short --branch
git fetch origin radioops-fax-diagnostics
git switch -c radioops-fax-diagnostics FETCH_HEAD
contrib/setup.sh backup
contrib/setup.sh --no-pull
```

If the working pilot is already checked out, use the following during idle time
on the control host and the receiver under test. Run once if they are the same.
Check for a clean tree and the radioops-fax-diagnostics branch first.

```sh
cd ~/openwebrx-k2aam
git status --short --branch
git rev-parse HEAD
git pull --ff-only origin radioops-fax-diagnostics
contrib/setup.sh --no-pull
```

Keep the printed commit for rollback. A control host with a newer Fleet
VERSION may skip this UI. Older receiver agents still work for existing tools.
To roll back, stop logging, switch to the original branch and rerun
contrib/setup.sh --no-pull. The history database remains on disk.

## First comparison

1. Use the 12–18 MHz profile. Keep a fixed RF state and manual IF reduction.
   Choose a steady carrier and a nearby clear channel on the waterfall. Both
   need to be in the active passband, at least 6 kHz apart and at least 4 kHz
   from the profile center. The suggested 14200 and 14210 kHz are placeholders.
2. Press **Measure pair**. The tool allows one second to settle then averages
   two seconds of linear S-meter power at each frequency using the same 6 kHz
   AM filter. It calculates 10 log10(mean power) in dB. The difference is
   signal-plus-noise versus the comparison channel. Nearby signals and fading
   can change it. A failed or interrupted sample never becomes a zero reading.
3. Change one gain setting, for example with the **Gain** button on the receiver page, and repeat in alternating order. Check
   the displayed profile, antenna port and gain configuration. These come
   from the OpenWebRX property stack. They cannot confirm hardware state,
   actual outdoor loop mode, instantaneous AGC gain or ADC overload.
4. **Log every 15 min** stores one pair per site on the control machine.
   The first scheduled check is usually within 30 seconds. It continues
   with the browser closed and across restarts. It skips unavailable
   profiles and pauses with fleet automation, rolling updates and beacon
   runs. Stop it before bench work. An in-progress sample may finish.
5. The gain table uses the latest on-air frequency pair, profile, center,
   sample rate and port. The hourly chart appears after two different local
   hours with matching gain and uses the browser time zone. Repeated readings
   of the same port may include different external antennas or loop modes.
   Keep external wiring fixed while logging and export a CSV before changes.
   CSV frequencies are Hz, timestamps UTC, levels raw dB and offsets dB.
   The control host keeps up to 3000 readings per site for 30 days in
   /var/lib/k2aam-fleet/receiver-lab.sqlite3. No IQ or audio is saved.

## Gain sweep

Use **Measure** and **SMG calibration** independently of the optimizer. The
sweep is an on-air test. Disconnect the generator and reconnect the antenna
before starting it. Repeat calibration after saving a different gain.

1. Pick one receiver. Keep its active HF profile and loop mode fixed. Stop
   logging, close receiver tabs and release any Gain override. Use a manual
   station IF reduction (20–59 dB). The RSPdx needs configured antenna labels.
2. Use a steady carrier and a quiet channel. Enter RF step indexes and IF
   reductions as comma-separated integers. Start with your current RF step
   and IF 40,45,50. The station pair is included automatically. Allow two
   to six distinct pairs. A larger IF reduction means less gain.
3. Confirm **Start sweep** and leave the page open. A baseline pins the
   active profile, port and configured gain. Each pair runs three times with
   the second pass reversed. Stop finishes the current point. A new listener
   ends the override. Background decoding can be affected during each trial.
4. Only the local k2aam-fleet TCP client can request a trial. Linux must allow
   OpenWebRX to read the loopback connection owner in /proc/net/tcp.
   Each point releases its overlay before returning. Disconnect, a profile
   change or a 14-second watchdog also releases it. If interrupted, check the
   station gain before trying again. No profile settings are written.
5. The suggested pair needs at least a 2 dB lead in median channel difference,
   a winning difference of at least 6 dB and a range no larger than 3 dB for
   the top two and station pair. These are screening thresholds. Verify on
   another signal and check for overload before saving a profile manually.
   Repeat on each profile and at different times of day. **History** keeps
   individual points and exports them with a shared trial timestamp.

## Gain Advisor

Open **Radio → Receiver Lab → Gain Advisor** after a sweep or a fresh
on-air measurement. This tab only reads history. It cannot change gain,
schedule trials, detect clipping or recalibrate the meter. With Weather Fax
Priority enabled, an active protected page blocks new sweep points. A point
already underway can finish. Repeat an interrupted sweep after the fax.

- Use the same receiver, profile ID, center, sample rate, antenna port,
  fixed station gain and set of trial combinations. Keep external loop
  mode unchanged. The lab cannot detect changes outside the SDR.
- Try three complete sweeps across at least two distinct steady carriers.
  Choose a nearby clear reference for each. Use the same RF state and
  IF reductions 40,45,50 for a first comparison, including station gain.
- The advisor uses the most recent baseline or measurement, up to 20
  minutes old. It considers the three most recent usable sweeps within
  two hours of the current browser time of day over the last seven days.
  It matches across midnight. Refresh the page to recheck the time window.
- A candidate must win all three by at least 2 dB over the runner-up
  and the station setting. The displayed improvement is the median
  difference versus station gain across those sweeps. The result is
  a candidate for a manual trial. Verify on another carrier, check
  for overload and repeat SMG calibration after a gain change.

## SMG calibration

Stop the schedule and arrange antenna downtime. Follow the
[generator precautions](../GAIN-AND-S-METER.md). Disable bias-T, set a
known low unmodulated signal, and account for any cable and pad losses.
Use 14200 kHz at −73 dBm at the SDR input with a quiet reference 10 kHz
away. Select **SMG calibration**. The test needs a manual IF setting
(the station's own, not a temporary one from the Gain button)
and at least a 15 dB difference. The suggested absolute offset equals
input dBm minus raw meter dB. Replace the profile offset with this
value manually. Browser-specific calibration can override it. Verify at
−85 and −53 dBm without changing gain. Repeat per gain profile.

## Verification

Run python3 -m unittest discover -s contrib/fleet/tests and
node contrib/fleet/tests/browser.cjs with Playwright and Chromium installed.
The tests use synthetic readings. Compare the pilot against the receiver
page and a known source before relying on field measurements.
