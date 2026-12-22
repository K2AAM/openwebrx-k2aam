# K2AAM NR

Better noise reduction for OpenWebRX+, as a receiver plugin. It runs in the
listener's browser, so it needs no fork patch, no csdr changes and no server CPU.

- **NR**: spectral noise reduction that keeps weak carriers and CW.
- **Notch**: removes steady tones (heterodynes) in voice modes.
- **Beacon**: longer analysis that digs out weak steady carriers.

## Install

On the receiver, set `PLUGINS` to the running install's
`htdocs/plugins/receiver` folder (find it with
`sudo find / -type d -path "*htdocs/plugins/receiver"`), then:

    BRANCH=master
    PLUGINS=/path/to/htdocs/plugins/receiver
    curl -L https://github.com/K2AAM/openwebrx-k2aam/archive/refs/heads/$BRANCH.tar.gz \
      | sudo tar xz -C "$PLUGINS" --strip-components=4 \
        "openwebrx-k2aam-$BRANCH/htdocs/plugins/receiver/k2aam_nr"

Running the same command again updates the plugin. (This fork's own `.deb`
already includes and loads it; this is for other OpenWebRX+ installs.)

Then add this line to `init.js` in that folder (once) and reload the page:

    Plugins.load('k2aam_nr');

Once audio starts, the browser console shows `k2aam_nr: active, 48000 Hz.`

## Use

The existing **NR button and slider** drive the noise reduction. The slider is
strength: far left is gentle (about 6 dB of noise reduction), the middle is
about 15 dB, far right is about 24 dB.

Two buttons appear beside the NR control: under the slider in the stock UI,
or in the noise reduction group of the K2AAM Dock and Console:

- **Notch** removes tones that sit still, such as a carrier on top of an SSB
  signal, within about a second. It works with NR on or off. It is only
  applied in USB, LSB, AM, SAM and FM, and not while a digital decoder (FT8
  and so on) is selected or in beacon mode.
- **Beacon** doubles the analysis frame and averages for longer. A steady
  carrier 20 dB below the passband noise gains about 5 dB of signal-to-noise
  at mid strength, where the normal mode gives nothing. Speech and fast CW
  sound smeared in this mode, and at full strength more faint steady tones
  are left in the background.

Everything is bypassed automatically in WFM, broadcast FM, IQ, DRM, DAB, HD
Radio and the digital voice modes, where it could only do harm. The server's
own NR is switched off while the plugin is active.

### From a custom UI

Anything that calls `UI.toggleNR()` or `UI.setNR()` controls the NR. The
buttons follow the stock NR control and the K2AAM Dock; any other UI can use:

    Plugins.k2aam_nr.setNotch(true)          // or false
    Plugins.k2aam_nr.setProfile('beacon')    // or 'normal'
    Plugins.k2aam_nr.getState()              // what is wanted and what is applied

## Limits

- Needs AudioWorklet, which browsers only provide on https:// pages and on
  localhost. On a plain http:// page the plugin stays out of the way and the
  stock NR works as before.
- Adds 43 ms of audio delay while NR or Notch is on, 85 ms in beacon mode.
- It works on the audio you hear. Server-side decoders and the MP3 recorder
  are not affected.
- It cannot remove impulse noise (switching supplies, ignition). That needs a
  noise blanker ahead of the channel filter, on the server.
- In normal mode a steady carrier needs to be a few dB above the noise in its
  own 23 Hz slice of spectrum; weaker than that and it is treated as noise.
- The notch treats any sustained pure tone as unwanted, so it will take the
  edge off held notes in music.

## Tuning

These can be changed live from the browser console while listening. Changes
last until the page is reloaded:

    Plugins.k2aam_nr.tune({ ddAlphaBase: 0.98 })

| Name | Default | Effect of raising it |
|---|---|---|
| `ddAlphaBase` | 0.97 | Less ringing in the background, but weak or fast signals open more slowly. Keep below 0.99 |
| `ddAlphaSlope` | 0.02 | Same, but only towards the strong end of the slider |
| `steadyThreshold` | 0.6 (beacon 0.4) | Fewer faint steady tones in the background, but weak carriers are lost sooner |
| `capFactor` | 1.0 | Lets steady carriers be learned as noise and removed |
| `notchMargin` | 4 | The notch leaves more of each tone and is less likely to touch speech |
| `notchDepth` | 0.01 | Shallower notches (0.01 is -40 dB, 0.1 is -20 dB) |

To make a setting permanent, change it in the `SpectralNR` constructor in
`k2aam_nr_worklet.js`. If you change `rise`, `smoothing`, `fall` or
`capFactor` there, re-measure the tracker bias and update `SpectralNR.BIAS`
and `SpectralNR.BIAS_BEACON`:

    node test/k2aam_nr/test.js htdocs/plugins/receiver/k2aam_nr/k2aam_nr_worklet.js calibrate

## Tests

    node test/k2aam_nr/test.js htdocs/plugins/receiver/k2aam_nr/k2aam_nr_worklet.js

Synthetic signals only: band-limited noise, steady and keyed tones, a
speech-like signal with a heterodyne, a noise level step, stereo, and CPU cost.

## Audio extras (0.6)

- **Peak** (CW only): a narrow filter centred on the CW tone. It follows the
  middle of the passband, so narrowing or shifting the filter moves it too.
  The CW tone keeps its loudness; everything around it drops about 12 dB.
- **A/B**: hold it to hear the audio without NR, Notch or Peak. The NR keeps
  learning underneath, so letting go returns to the processed audio at once.
- **Audio** panel in the K2AAM Dock / Console: bass (250 Hz shelf), mid
  (1.2 kHz) and treble (2.5 kHz shelf), each -12..+12 dB, with presets.
- **Per-mode memory**: NR on/off, strength, Notch and Beacon are remembered
  separately for SSB, CW, AM and FM.
- **AM treble**: in AM and SAM the NR's deepest cut above about 1.2 kHz is
  half as deep, so speech consonants survive. On white noise at mid strength:
  -15 dB of treble noise reduction becomes -8 dB; the low end is unchanged.

All of this runs in the listener's browser and changes only their audio.

## Voice (0.7)

**Voice** swaps the spectral NR for RNNoise 0.2, a small neural network
trained to keep speech and remove everything else. It is offered in USB, LSB,
AM and SAM only; elsewhere the normal NR runs. It removes CW, carriers and
data signals by design, so leave it off for those.

- The NR slider blends: far left is 40% RNNoise and 60% original audio, far
  right is RNNoise only. Blending keeps weak speech from turning gated or
  robotic. The two are time-aligned, so the mix does not sound hollow.
- `rnnoise.wasm` (about 1.5 MB) is downloaded the first time a listener turns
  Voice on, not on page load. It needs a browser with WebAssembly SIMD (any
  current Chrome, Edge, Firefox or Safari 16.4+); without it the normal NR
  stays in charge and the button's tooltip says why.
- Notch, A/B, EQ and per-mode memory work with it. Adds about 30 ms of delay
  and a few percent of one CPU core.

How it was built and tested: `contrib/rnnoise/README.md`.

## Noise blanker (0.8)

The **NB** button removes impulse noise: clicks and buzz made of very short pulses. Unlike everything
else in this plugin it runs on the server, because it has to work on the radio signal before the
channel filter smears each pulse out. It needs the K2AAM fork; on any other server the button does
not appear. It is per listener: your NB setting changes nobody else's audio.

Click the button to step through:

- **Off**
- **NB**: looks at the signal near where you are tuned, after it has been narrowed down. Right for
  slow pulses that are far apart: power lines, electric fences, ignition.
- **NB W** (wide): looks at everything the SDR is receiving, at full sample rate, where a pulse is
  only one or two samples long. This is the one that can cut fast switching-supply noise. A strong
  signal anywhere in the SDR's bandwidth raises the level a pulse must exceed, so it can do less on
  a band full of broadcast stations.

A pulse is any sample more than 12 dB above the typical (median) level. Each one is replaced by a
straight line between its neighbours. If more than 30% of a stretch would be replaced, that is not
impulse noise and the blanker leaves it alone.

While NB is on, a short slider appears beside the button. It sets that threshold, from 6 to 24 dB:
slide left to catch weaker pulses, right if the blanker starts to touch the signal. The setting is
remembered. From the console, `Plugins.k2aam_nr.setNB(2, 9)` selects wide mode with a 9 dB
threshold (3 to 40).

What it does not do: steady hiss, carriers, or noise whose pulses run together. It also acts before
the demodulator, so it changes what the decoders (FT8, HFDL and so on) receive from that listener's
own channel. Background decoding services are not affected.

On the server it is `csdr/module/noiseblanker.py`, a Python module using NumPy, placed in the
Selector chain; no csdr or pycsdr changes. Measured cost in wide mode at 2 MS/s is about 3% of one
core per listener using it. Without NumPy on the server (`python3-numpy`) NB is unavailable and
everything else works as before.

Tests: `python3 test/k2aam_nb/test_noiseblanker.py` runs it in a real pycsdr chain on synthetic
signals.

## Zero (0.9)

The **Zero** button snaps onto a signal and zero-beats it. **Double-clicking the waterfall** tunes
there, as a click always does, and then does the same. It works in three steps:

1. **By ear.** If a steady carrier is already audible in the filter (CW, USB, LSB), it is tuned
   exactly and nothing else happens. A stronger signal nearby is ignored, so Zero never jumps away
   from what you are listening to.
2. **By the waterfall.** Otherwise it finds the strongest signal near the dial, within 2.5 kHz in
   CW and 5 kHz in other modes, and tunes to it. It goes by the strongest each part of the band
   has been over the last three seconds, so a voice is still found between words. This is the same idea as the rig skin's AUTO key
   and is as exact as the waterfall's resolution, a few hundred hertz per bin at most.
3. **By ear again.** Where a carrier can be heard as a tone it is then tuned to the hertz: always
   in CW, and in USB / LSB when the signal is a bare carrier (it is parked at 1 kHz of audio for
   one measurement, then the dial is put on it).

Where the dial ends up:

- **CW:** the tone is on the CW pitch, so the display shows the carrier's frequency.
- **USB / LSB, bare carrier:** the dial is on the carrier, so its tone has dropped to zero.
- **USB / LSB, voice:** there is no carrier to measure, so the dial goes just outside the edge of
  the signal on its carrier side: below it in USB, above it in LSB. Speech starts about 300 Hz
  from the carrier and that side is the strongest and sharpest part of the signal. (The middle is
  no guide: speech is much stronger at its low end, which pulls the middle several hundred hertz
  towards the carrier.) Expect a hundred hertz or two of error and finish by ear. For the same
  reason, a voice that is already within 400 Hz of where Zero would put it is left exactly where
  it is, so pressing Zero on a station you have tuned does not disturb it.

In sideband the filter also holds voices and music, and a held note can stand out from the
background as far as a carrier does. So by ear a tone only counts as a carrier there when it is one
sharp line (12 dB above what lies 4 to 20 Hz either side of it) that stays put (the two halves of
the measuring window agree on its frequency within 2.5 Hz). Voices fail both tests. CW mode skips
them, because slow keying leaves gaps.
- **AM, FM and other modes:** the signal is centred on the dial, to the nearest 10 Hz.

The button shows how far the dial moved ("+37 Hz", "-2.20 kHz") for a moment, or "none" when
nothing stood out: 16 dB above the background by ear, 10 dB above the floor on the waterfall. It
is greyed out while a decoder (FT8 and the like) is running, since those use fixed dial
frequencies.

Listening is done on the audio before any noise reduction, so NR, Notch and Voice settings do not
affect it. `Plugins.k2aam_nr.zeroBeat()` does the same from the console and returns a Promise of
`{ ok, moved, how }` or `{ ok: false, reason }`.

Tests: `node test/k2aam_nr/zero_test.js htdocs/plugins/receiver/k2aam_nr/k2aam_nr_worklet.js`

## In the K2AAM Dock / Console (0.91)

Zero and NB stay in the strip. Voice, Beacon, Notch, Peak and A/B are in the pop-up beside them,
whose button names what is on ("NR: Voice", or "NR: Voice +1" with Notch as well) or reads
"NR options". On phones the squelch and noise
reduction each get a full-width row, and the NB level is set in the pop-up. With stock controls the
buttons are laid out as before.
