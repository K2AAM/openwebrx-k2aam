# Set the gain and calibrate the S-meter

For the SDRplay RSPdx and RSPdx-R2. Set the gain first: a calibration only holds for the gain it was
made at. Allow about ten minutes, plus a look after dark.

You need a signal generator for the calibration, but not for setting the gain.

## 1. Set the gain

In **Settings → SDR devices and profiles → the RSPdx**:

| Setting | Start with | Range |
| --- | --- | --- |
| **IF gain reduction** | *Specify manual gain*, **40** | 20 to 59 |
| **RF gain reduction** | What you have now, or **3** if it is not set | 0 to 27 |

**These numbers work backwards.** They are gain *reduction*, so a bigger number means less gain. An IF
value of 20 is already the most gain; do not enter 0. IF steps are 1 dB each. RF steps are not: each
one is a different amount, depending on the band.

If a profile has its own gain setting, it is used instead of the device's. Change it there too.

Now connect the antenna and adjust:

- **Too little gain:** unplugging the antenna barely changes the noise floor. Lower the IF number to
  35 or 30. The noise should rise about 6 to 10 dB when the antenna is plugged in.
- **Too much gain:** ghost signals appear, or the whole waterfall jumps when a strong station comes on.
  Raise the IF number to 45 or 50, or raise the RF number by one or two.

**Check again after dark**, when shortwave broadcasters are strongest. A setting that is fine in the
afternoon can overload in the evening.

### Changing the gain while listening

The Console has the two controls a receiver has. On narrower screens and phones they are behind the
**AGC** button.

**AGC: Off, Slow, Med, Fast.** This is your own. Nobody else hears it, and your browser remembers it for
SSB, CW and AM separately. With AGC off, a slider sets the gain by hand, starting at about the same
loudness. FM does not need AGC and has none here.

**RF gain: Auto or a knob.** There is one radio, so everyone listening hears this one.

- *Auto* lets the radio set its IF gain. Moving the knob takes over again.
- Right is more gain. The knob moves the IF gain first and uses the RF steps only at the ends.
- It is not saved. It goes back 30 minutes after the last change, when the profile changes, a minute
  after the last listener leaves, or when you press *Reset*. To keep a setting, enter it in the table above.
- Any listener may use it. To prevent that, add *Let listeners change the RF gain* to the SDR in
  Settings and leave it unticked. You can still change it while signed in to Settings in the same
  browser (reload the page after signing in), or with the magic key if the station has one.
- **S-units** are corrected while both the station and you use manual gain. On Auto they are hidden,
  because the radio moves the gain without saying how far.

**Auto or manual?** Manual keeps the S-meter, the waterfall and the noise history comparable, so it is
the better standard setting for a station. Auto suits a band where the signals change a lot, for
example at dusk.

The knob covers the RF gain as well if the SDR has *Antenna button labels* (an RSPdx). Otherwise it
moves the IF gain only.

## 2. Before connecting the generator

- **Keep the level low.** SDRplay's limit for the antenna input is **0 dBm** continuous, and many
  generators can go well above that. Set -73 dBm *before* plugging in.
- **Turn off Bias-T** in the RSPdx settings, so it does not feed DC into the generator.
- **Check the generator's level** on something you trust, such as a TinySA. The S-meter can only be as
  accurate as this level.

## 3. Calibrate

1. Unplug the antenna and connect the generator to the same port.
2. Set the generator to **7.200 MHz, -73 dBm**, modulation off.
3. On the receiver page, choose the 40 m profile, pick **AM** and tune to 7.200 MHz. Leave NB off.
4. **Check that AGC is off:** note the dB reading, then raise IF gain reduction by 10. The reading
   should fall about 10 dB. If it does not move, AGC is still on or the profile has its own gain
   setting. Put the number back afterwards.
5. Click the **signal meter**, leave the level at -73, wait two seconds and press **Calibrate**. The
   meter should read **S9**.
6. Change the generator's level and compare:

   | Generator | Meter |
   | --- | --- |
   | -53 dBm | S9+20 |
   | -73 dBm | S9 |
   | -85 dBm | S7 |
   | -97 dBm | S5 |

   If only the low levels read too high, that is the noise floor. If the steps are uneven higher up,
   the gain is still moving.

## 4. Save it for everyone

So far the calibration is only in your browser. Copy the number it gave you into **S-meter
calibration** in the RSPdx device settings, and every listener gets S-units.

A profile with a different gain needs its own number. Calibrate on that profile with **Use for every
profile of this radio** unticked, then enter the number in the profile's settings.

Turn off the generator's output, reconnect the antenna, and turn Bias-T back on if your antenna uses it.

## Good to know

- Changed the gain later? Calibrate again.
- The meter shows the level arriving at the RSPdx, including any gain from an antenna amplifier. It is
  good for comparing signals, but will not exactly match another station's S-meter.
- Above 30 MHz S9 is -93 dBm, not -73. The meter allows for that.
