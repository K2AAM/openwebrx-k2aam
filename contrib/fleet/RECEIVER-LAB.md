# Receiver Lab pilot

Open **Radio → Receiver Lab** with a RadioOps account that has terminal access.
No Codex service, new port or extra SSH permission is needed. Each measurement
uses a temporary local OpenWebRX client with its own AM demodulator. It consumes
a client slot and CPU for several seconds. It sends no profile, RF gain, antenna
or rig commands. The receiver must have one running SDR. Test one site first.

## Install from a clean checkout

This pilot is based on RadioOps 2.0 on master. Do not replace a newer RadioOps
installation or a checkout with local changes. The update can restart services.
Pick an idle period. On the control host and the receiver being tested, run
the normal setup from the test branch. If they are the same machine, run once.

```sh
cd ~/openwebrx-k2aam
git status --short --branch
git fetch origin radioops-receiver-lab
git switch -c radioops-receiver-lab FETCH_HEAD
contrib/setup.sh --no-pull
```

For an already checked out pilot branch use git switch radioops-receiver-lab
and review updates before running setup. A control host with a newer Fleet
VERSION may skip this UI. Older receiver agents still work for existing tools.
To roll back, stop logging, switch to the original branch and rerun
contrib/setup.sh --no-pull. The history database remains on disk.

## First comparison

1. Use the 10–20 MHz profile. Keep a fixed RF state and manual IF reduction.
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
