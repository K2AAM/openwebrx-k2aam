# K2AAM noise logger

Every 15 minutes (every hour when switched on from the [Fleet page](../fleet/README.md)), while nobody is
listening, steps the receiver through the ham bands. For each band it takes the profile that shows most of
it, preferring one with the ID ham160m … ham10m, reads ~2 s of raw IQ from the SDR connector on each, and stores per band:

- **floor_db**: 20th percentile of the band's spectrum, dBFS/Hz. The RSPdx runs IF AGC, so this is a trend
  per band, not a calibrated level.
- **activity**: share of the band more than 10 dB above that floor.
- **hum_db / hum_hz**: 60/120 Hz modulation of the quiet noise bins (mains-synchronous RFI), dB above
  the envelope background. ~0 none, 6+ clearly present.
- a ~2 kHz-resolution spectrum snapshot per band (kept 30 days) for later RFI/comb hunting.

Profile switches are spaced 11 s apart: OpenWebRX bans a client (12 h) that switches faster than ~10 s.
A sweep takes ~2 minutes, stops if a listener connects, and returns the receiver to its previous profile.

The Prop panel's **Noise** tab reads `/k2aam/noise.json` (owrx/controllers/k2aam_noise.py).

Install: `sudo sh contrib/noise-logger/install.sh`. Test without writing: `k2aam-noise-logger --once --dry-run`.
`humcheck.py <samp_rate>`: compares 120 Hz modulation on noise vs the strongest carrier (antenna RFI vs receiver).
