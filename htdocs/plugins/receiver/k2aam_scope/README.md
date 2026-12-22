# K2AAM Scope

S-units and a peak marker on the signal meter, waterfall averaging, peak hold on the spectrum, and a
readout of the signal under the pointer. The K2AAM Dock and Console load it by themselves. Everything
happens in the listener's browser and changes nothing for others.

## S-meter

A thin marker shows the recent peak: it waits a second, then falls 12 dB a second.

S-units appear once the meter is calibrated, because the receiver only knows levels relative to its
own full scale. Click the meter, feed a steady carrier of known level into the antenna input (-73 dBm
is S9 below 30 MHz), tune it in, wait two seconds and press **Calibrate**. That is stored in the
browser. To give every listener S-units, enter the number it reports as **S-meter calibration** in
the SDR device or profile settings; a browser's own calibration takes precedence.

A calibration holds for one gain setting. With AGC on, the reading moves with the gain and S-units
mean nothing. Profiles with a different gain need their own number.

Step by step, with the gain settings: [Gain and S-meter](../../../../contrib/GAIN-AND-S-METER.md).

S9 is -73 dBm up to 30 MHz and -93 dBm above; one S-unit is 6 dB.

## Waterfall menu

- **Averaging**: ½, 2 or 6 seconds. Steadies the noise so weak, steady carriers show; smears Morse and
  voice. Automatic levels follow the averaged picture. Decoders, the scanner and Zero are unaffected.
- **Peak hold**: a line on the spectrum at the highest level seen, either falling 2 dB a second or
  held until cleared. It follows single waterfall lines, so it catches short bursts.
- **Signal details under the pointer**: strength over the noise, width, and any bookmark or spot there.
  Desktop only. Strength is compared with the noise around it, not in S-units.

- **Show only the frequency labels that fit**: where labels would pile up, the most useful one stays
  (your own bookmarks, then digital calling frequencies, spots, station lists) with a count such as
  "+12". Click the count for the list, or zoom in to bring more out.

## Back to the tuned signal

When the waterfall is zoomed in and scrolled away from the frequency being heard, a button with that
frequency and an arrow appears at the edge it lies beyond. Pressing it scrolls back at the same zoom.

From the console: `Plugins.k2aam_scope.setAveraging(2)`, `.setPeakHold('fall')`, `.calibrate(-73)`.

Tests: see `test/k2aam_scope/sim.cjs`.
