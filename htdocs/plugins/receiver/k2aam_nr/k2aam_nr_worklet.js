/*
 * K2AAM NR - spectral noise reduction for OpenWebRX+ (audio worklet part).
 *
 * Runs in the browser, between the OpenWebRX+ audio worklet and the volume
 * control. Nothing here touches the server.
 *
 * How it works, per overlapping FFT frame:
 *   1. Track the noise floor in every frequency bin: the estimate falls
 *      quickly when a bin gets quieter and rises only slowly when it gets
 *      louder, so speech and keyed signals do not drag it up.
 *   2. Stop steady narrow signals (carriers, beacons, heterodynes) from
 *      being learned as noise: no bin's noise estimate may exceed the level
 *      of the broadband noise around it by more than a small factor.
 *   3. Turn signal-to-noise ratio into a gain per bin with the
 *      "decision-directed" rule (Ephraim & Malah), which smooths the gain
 *      over time and avoids the watery artifacts of a hard gate.
 *   4. Give weak steady carriers a second chance: a slow average per bin
 *      opens the gain for signals too weak to register frame by frame.
 *   5. Never attenuate below a floor set by the strength control, so the
 *      background stays natural instead of pumping to silence.
 *
 * Two extras share the same FFT frames:
 *   - Auto-notch: finds narrow tones that stay put (heterodynes, carriers)
 *     and pulls them down to the level of the audio around them.
 *   - Beacon profile: twice the frame length and longer averaging, to dig
 *     out weak steady carriers at the cost of smearing speech and fast CW.
 *
 * Also:
 *   - Treble tilt (used for AM): above about 1.2 kHz the attenuation floor is
 *     only half as deep. Speech treble (consonants) sits close to the noise,
 *     so without this it is pulled down with the hiss and AM sounds muffled.
 *   - Bypass (the A/B button): everything keeps running and learning, but
 *     the output is the unprocessed audio with the same delay, so switching
 *     back is instant and the comparison is fair.
 */

'use strict';

// ---------------------------------------------------------------------------
// Radix-2 complex FFT, in place, on separate real/imaginary arrays.
// ---------------------------------------------------------------------------
class FFT {
    constructor(size) {
        this.size = size;
        this.rev = new Uint32Array(size);
        var bits = Math.round(Math.log2(size));
        for (var i = 0; i < size; i++) {
            var r = 0;
            for (var b = 0; b < bits; b++) if (i & (1 << b)) r |= 1 << (bits - 1 - b);
            this.rev[i] = r;
        }
        this.cos = new Float64Array(size / 2);
        this.sin = new Float64Array(size / 2);
        for (var k = 0; k < size / 2; k++) {
            this.cos[k] = Math.cos(2 * Math.PI * k / size);
            this.sin[k] = Math.sin(2 * Math.PI * k / size);
        }
    }

    // inverse = true computes the unscaled inverse transform
    transform(re, im, inverse) {
        var n = this.size, rev = this.rev, cos = this.cos, sin = this.sin;
        var i, j, k, t;
        for (i = 0; i < n; i++) {
            j = rev[i];
            if (j > i) {
                t = re[i]; re[i] = re[j]; re[j] = t;
                t = im[i]; im[i] = im[j]; im[j] = t;
            }
        }
        for (var len = 2; len <= n; len <<= 1) {
            var half = len >> 1, step = n / len;
            for (i = 0; i < n; i += len) {
                for (j = 0, k = 0; j < half; j++, k += step) {
                    var wr = cos[k], wi = inverse ? sin[k] : -sin[k];
                    var a = i + j, b = a + half;
                    var xr = re[b] * wr - im[b] * wi;
                    var xi = re[b] * wi + im[b] * wr;
                    re[b] = re[a] - xr; im[b] = im[a] - xi;
                    re[a] += xr; im[a] += xi;
                }
            }
        }
    }
}

// ---------------------------------------------------------------------------
// The noise reduction itself. Feed it audio one sample block at a time with
// process(); it adds a fixed delay of one FFT length.
// ---------------------------------------------------------------------------
class SpectralNR {
    // profile: 'normal' or 'beacon'
    constructor(sampleRate, profile) {
        // About 43 ms frames: 23 Hz bins at 48 kHz, fine enough to separate
        // a carrier from the noise around it. The beacon profile doubles it.
        var size = 2048;
        while (sampleRate / size > 30 && size < 8192) size <<= 1;
        while (sampleRate / size < 15 && size > 512) size >>= 1;
        var beacon = profile === 'beacon';
        if (beacon) size <<= 1;
        this.profile = beacon ? 'beacon' : 'normal';

        this.sampleRate = sampleRate;
        this.size = size;
        this.hop = size >> 2;
        this.bins = (size >> 1) + 1;
        this.fft = new FFT(size);
        this.framesPerSec = sampleRate / this.hop;

        // Square-root Hann window, used for both analysis and synthesis.
        // With 75% overlap the squared windows sum to 2.
        this.window = new Float64Array(size);
        for (var i = 0; i < size; i++) {
            this.window[i] = Math.sqrt(0.5 - 0.5 * Math.cos(2 * Math.PI * i / size));
        }

        // Per-channel streaming buffers (0 = left, 1 = right)
        this.xin = [new Float64Array(size), new Float64Array(size)];
        this.ola = [new Float64Array(size), new Float64Array(size)];
        this.out = [new Float64Array(this.hop), new Float64Array(this.hop)];
        this.re = [new Float64Array(size), new Float64Array(size)];
        this.im = [new Float64Array(size), new Float64Array(size)];
        this.fill = 0;

        // Per-bin state
        this.power = new Float64Array(this.bins);     // this frame's power
        this.smooth = new Float64Array(this.bins);    // lightly smoothed power
        this.noise = new Float64Array(this.bins);     // tracked noise floor
        this.steady = new Float64Array(this.bins);    // slow average, for carriers
        this.cap = new Float64Array(this.bins);       // tone-protection ceiling
        this.gain = new Float64Array(this.bins);      // gain applied this frame
        this.prevGain = new Float64Array(this.bins);  // unfloored gain, last frame
        this.prevPost = new Float64Array(this.bins);  // SNR estimate, last frame
        this.hold = new Float64Array(this.bins);      // sustained level, for the notch
        this.notchRef = new Float64Array(this.bins);  // level of the surroundings
        this.notchGain = new Float64Array(this.bins).fill(1);

        // Tuning constants. See the README for what each one trades off.
        this.smoothing = Math.exp(-1 / (0.021 * this.framesPerSec)); // power smoothing
        this.fall = 1 - Math.exp(-1 / (0.10 * this.framesPerSec)); // 100 ms fall
        this.rise = Math.pow(10, (9 / 10) / this.framesPerSec);     // 9 dB/s rise
        this.bias = beacon ? SpectralNR.BIAS_BEACON : SpectralNR.BIAS; // tracker bias fix
        this.ddAlphaBase = 0.97;                             // gain smoothing at
        this.ddAlphaSlope = 0.02;                            // strength 0, and slope
        this.capFactor = 1.0;                                // ceiling vs neighbours
        // Slow path for steady carriers: builds up over ~0.6 s, lets go in ~0.1 s
        // (beacon profile: averages for longer, so it can open on less)
        this.steadyRise = 1 - Math.exp(-1 / ((beacon ? 1.5 : 0.60) * this.framesPerSec));
        this.steadyFall = 1 - Math.exp(-1 / ((beacon ? 0.2 : 0.10) * this.framesPerSec));
        this.steadyThreshold = beacon ? SpectralNR.BEACON_THRESHOLD : 0.6;
        this.steadyClamp = 4.0;
        // Auto-notch: a bin counts as a tone once its sustained level stands
        // this far above the audio around it, and is pulled down to that line.
        this.setNotchRise(40);                               // dB per second
        this.holdFall = 1 - Math.exp(-1 / (0.03 * this.framesPerSec));
        this.notchQuantile = 0.75;
        this.notchMargin = 4.0;                              // 6 dB
        this.notchDepth = 0.01;                              // at most -40 dB
        this.notchSlew = 1 - Math.exp(-1 / (0.05 * this.framesPerSec));
        this.nrOn = true;
        this.notchOn = false;
        this.bypass = false;
        this.unity = new Float64Array(this.bins).fill(1);
        this.floorBins = new Float64Array(this.bins);
        this.tilt = 0;
        this.capHalfWidth = Math.max(4, Math.round(550 / (sampleRate / size)));
        this.capStep = Math.max(1, Math.round(this.capHalfWidth / 4));
        this.capEvery = 4;                                   // frames between updates
        this.capScratch = new Float64Array(2 * this.capHalfWidth + 1);
        this.capGrid = new Float64Array(Math.ceil(this.bins / this.capStep) + 2);

        this.frames = 0;
        this.primed = false;
        // Frames quieter than about -80 dBFS count as silence. The sum over
        // bins of windowed FFT power is size^2 / 4 times the mean square.
        this.silence = 1e-8 * size * size / 4;
        // When nearly every bin sits well above its noise estimate for a
        // while, the floor itself has moved (band, antenna or gain change):
        // catch up quickly instead of at the normal cautious rate.
        this.fastRise = Math.pow(10, (60 / 10) / this.framesPerSec);
        this.jumpAfter = Math.round(0.3 * this.framesPerSec);
        this.jumpFrames = 0;
        this.live = 0;
        this.capDue = this.notchDue = true;
        this.setStrength(0.5);
    }

    // strength: 0 (gentle) .. 1 (aggressive)
    setStrength(strength) {
        strength = Math.min(1, Math.max(0, strength));
        this.strength = strength;
        // deepest attenuation allowed: -6 dB .. -24 dB. Going deeper makes the
        // background so quiet that every stray bin is heard as a tone.
        this.floor = Math.pow(10, -(6 + 18 * strength) / 20);
        this.updateFloor();
        // gain smoothing: more of it at high strength, where stray bins that
        // open for a frame or two (ringing) are most exposed
        this.ddAlpha = this.ddAlphaBase + this.ddAlphaSlope * strength;
        // how much to over-estimate the noise: 1.0 .. 1.3
        this.over = 1 + 0.3 * strength;
    }

    // tilt: 0 (flat) .. 1 (treble floor half as deep, in dB, above ~1.2 kHz)
    setTilt(tilt) {
        this.tilt = Math.min(1, Math.max(0, tilt || 0));
        this.updateFloor();
    }

    updateFloor() {
        if (!this.floorBins) return; // called from setStrength during construction
        var floorDb = -(6 + 18 * this.strength), hz = this.sampleRate / this.size;
        for (var k = 0; k < this.bins; k++) {
            // ramp from 1.2 kHz to 3 kHz
            var ramp = Math.min(1, Math.max(0, (k * hz - 1200) / 1800));
            this.floorBins[k] = Math.pow(10, floorDb * (1 - 0.5 * this.tilt * ramp) / 20);
        }
    }

    setNotchRise(dbPerSec) {
        this.holdRise = Math.pow(10, (dbPerSec / 10) / this.framesPerSec);
    }

    reset() {
        for (var c = 0; c < 2; c++) {
            this.xin[c].fill(0); this.ola[c].fill(0); this.out[c].fill(0);
        }
        this.smooth.fill(0); this.noise.fill(0); this.cap.fill(0); this.steady.fill(0);
        this.prevGain.fill(0); this.prevPost.fill(0);
        this.hold.fill(0); this.notchRef.fill(0); this.notchGain.fill(1);
        this.fill = 0; this.frames = 0; this.primed = false; this.jumpFrames = 0; this.live = 0;
        this.capDue = this.notchDue = true;
    }

    get latency() { return this.size; }

    // Process `length` samples. inR/outR may be null for mono.
    process(inL, inR, outL, outR, length) {
        var stereo = !!inR;
        var hop = this.hop, base = this.size - hop;
        var xl = this.xin[0], xr = this.xin[1];
        var ol = this.out[0], or = this.out[1];
        for (var i = 0; i < length; i++) {
            xl[base + this.fill] = inL[i];
            outL[i] = ol[this.fill];
            if (stereo) {
                xr[base + this.fill] = inR[i];
                outR[i] = or[this.fill];
            }
            if (++this.fill === hop) {
                this.frame(stereo);
                this.fill = 0;
            }
        }
    }

    // Run one FFT frame over the most recent `size` input samples.
    frame(stereo) {
        var n = this.size, hop = this.hop, bins = this.bins;
        var win = this.window, channels = stereo ? 2 : 1;
        var c, i, k;

        for (c = 0; c < channels; c++) {
            var re = this.re[c], im = this.im[c], x = this.xin[c];
            for (i = 0; i < n; i++) { re[i] = x[i] * win[i]; im[i] = 0; }
            this.fft.transform(re, im, false);
        }

        // Power per bin, averaged over channels so both share one gain
        // and the stereo image is preserved.
        var power = this.power;
        for (k = 0; k < bins; k++) {
            var p = this.re[0][k] * this.re[0][k] + this.im[0][k] * this.im[0][k];
            if (stereo) {
                p = 0.5 * (p + this.re[1][k] * this.re[1][k] + this.im[1][k] * this.im[1][k]);
            }
            power[k] = p;
        }

        // Digital silence (squelch closed, stream gap) says nothing about the
        // noise floor. Learning from it would leave the estimate at zero, and
        // the filter doing nothing for many seconds once audio returns.
        var total = 0;
        for (k = 0; k < bins; k++) total += power[k];
        this.live = total > this.silence ? this.live + 1 : 0;
        // The first frames after silence still contain part of it, so they
        // are too quiet to learn from. Wait for one that is all audio.
        var whole = this.live >= this.size / this.hop;
        if (whole) this.updateNoise();
        if (whole || (this.live > 0 && this.primed)) this.updateGain();
        else this.gain.fill(1);

        // Apply the gain, go back to the time domain, overlap-add. In bypass
        // the state above is still updated, but the audio passes unchanged.
        var gain = this.bypass ? this.unity : this.gain;
        var scale = 1 / (2 * n); // 1/n for the inverse FFT, 1/2 for the windows
        for (c = 0; c < channels; c++) {
            re = this.re[c]; im = this.im[c];
            for (k = 0; k < bins; k++) {
                re[k] *= gain[k]; im[k] *= gain[k];
                if (k > 0 && k < n - k) { re[n - k] *= gain[k]; im[n - k] *= gain[k]; }
            }
            this.fft.transform(re, im, true);
            var ola = this.ola[c], out = this.out[c];
            for (i = 0; i < n; i++) ola[i] += re[i] * win[i] * scale;
            for (i = 0; i < hop; i++) out[i] = ola[i];
            ola.copyWithin(0, hop);
            ola.fill(0, n - hop);
            this.xin[c].copyWithin(0, hop);
        }
        this.frames++;
    }

    updateNoise() {
        var bins = this.bins, power = this.power, smooth = this.smooth, noise = this.noise;
        var a = this.smoothing, fall = this.fall, rise = this.rise, k;

        if (!this.primed) {
            // First frame: start from what we hear instead of from silence.
            for (k = 0; k < bins; k++) { smooth[k] = power[k]; noise[k] = power[k]; this.steady[k] = power[k]; }
            this.hold.fill(0);
            // the neighbourhood levels below must be worked out from this
            // first real frame, not left at zero until their next update
            this.capDue = this.notchDue = true;
            this.primed = true;
        }

        if (this.jumpFrames > this.jumpAfter) rise = this.fastRise;
        var active = 0, above = 0, lift = 10 * this.bias, quiet = this.silence / bins * 1e-3;
        for (k = 0; k < bins; k++) {
            var s = smooth[k] = a * smooth[k] + (1 - a) * power[k];
            if (s > quiet) { active++; if (s > noise[k] * lift) above++; }
            if (s < noise[k]) noise[k] += (s - noise[k]) * fall;
            else noise[k] = Math.min(noise[k] * rise + 1e-30, s);
        }
        this.jumpFrames = active > 8 && above > 0.9 * active ? this.jumpFrames + 1 : 0;

        // Tone protection: every few frames, work out how loud the broadband
        // noise is around each bin (upper quartile across neighbouring bins)
        // and do not let any single bin's estimate climb far above that.
        if (this.capDue || this.frames % this.capEvery === 0) {
            this.quantile(noise, this.cap, 0.75);
            this.capDue = false;
        }
        var cap = this.cap, f = this.capFactor;
        for (k = 0; k < bins; k++) {
            var limit = cap[k] * f;
            if (noise[k] > limit) noise[k] = limit;
            // let the ceiling rise with the estimates between its updates,
            // otherwise it would slow down recovery when the band gets noisier
            cap[k] *= rise;
        }
    }

    // For every bin, the q-th quantile of `src` over the neighbouring bins
    // (about +-550 Hz), written to `dst`. Narrow peaks do not move it.
    quantile(src, dst, q) {
        var bins = this.bins, noise = src, half = this.capHalfWidth;
        var step = this.capStep, grid = this.capGrid, scratch = this.capScratch;
        var g = 0, k, i, j;
        for (k = 0; k < bins + step; k += step, g++) {
            var centre = Math.min(k, bins - 1);
            var lo = Math.max(0, centre - half), hi = Math.min(bins - 1, centre + half);
            var count = 0;
            // insertion sort of the neighbourhood
            for (i = lo; i <= hi; i++) {
                var v = noise[i];
                for (j = count; j > 0 && scratch[j - 1] > v; j--) scratch[j] = scratch[j - 1];
                scratch[j] = v;
                count++;
            }
            grid[g] = scratch[Math.min(count - 1, Math.floor(count * q))];
        }
        grid[g] = grid[g - 1];
        // interpolate the coarse grid back onto every bin
        var cap = dst;
        for (k = 0; k < bins; k++) {
            var pos = k / step, idx = Math.floor(pos), frac = pos - idx;
            cap[k] = grid[idx] * (1 - frac) + grid[idx + 1] * frac;
        }
    }

    updateGain() {
        if (this.nrOn) this.updateNrGain(); else this.gain.fill(1);
        if (this.notchOn) this.applyNotch();
    }

    // Auto-notch. `hold` follows the level a bin has kept up continuously:
    // it drops at once when the bin goes quiet and climbs back only slowly,
    // so it stays low for speech, whose harmonics come and go and wander in
    // pitch, and settles on anything that just sits there.
    applyNotch() {
        var bins = this.bins, level = this.smooth, hold = this.hold;
        var rise = this.holdRise, fall = this.holdFall, k;
        for (k = 0; k < bins; k++) {
            var p = level[k], h = hold[k];
            if (p < h) h += (p - h) * fall;
            else { h = h * rise; if (h < p * 1e-3) h = p * 1e-3; if (h > p) h = p; }
            hold[k] = h;
        }
        if (this.notchDue || this.frames % this.capEvery === 0) {
            this.quantile(hold, this.notchRef, this.notchQuantile);
            this.notchDue = false;
        }
        var ref = this.notchRef, ng = this.notchGain, gain = this.gain;
        var margin = this.notchMargin, depth = this.notchDepth, slew = this.notchSlew;
        for (k = 0; k < bins; k++) {
            var line = margin * ref[k];
            var target = hold[k] > line && hold[k] > 0 ? Math.sqrt(line / hold[k]) : 1;
            if (target < depth) target = depth;
            ng[k] += (target - ng[k]) * slew;
            gain[k] *= ng[k];
        }
    }

    updateNrGain() {
        var bins = this.bins, power = this.power, noise = this.noise;
        var gain = this.gain, prevGain = this.prevGain, prevPost = this.prevPost;
        var alpha = this.ddAlpha, floorBins = this.floorBins, steady = this.steady;
        var up = this.steadyRise, down = this.steadyFall, thr = this.steadyThreshold;
        var clamp = this.steadyClamp;
        var noiseScale = this.bias * this.over;
        for (var k = 0; k < bins; k++) {
            var nz = noise[k] * noiseScale + 1e-30;
            var post = power[k] / nz;                 // SNR seen in this frame
            var prio = alpha * prevGain[k] * prevGain[k] * prevPost[k]
                     + (1 - alpha) * Math.max(post - 1, 0); // smoothed SNR
            // Steady signals too weak to open the fast path above still stand
            // out once averaged over time. Bursty signals such as speech do
            // not build up here because the average lets go quickly.
            var st = steady[k];
            var target = post < clamp ? power[k] : clamp * nz; // strong bursts must not charge it
            st += (target - st) * (target > st ? up : down);
            steady[k] = st;
            var slow = st / nz - thr;
            if (slow > prio) prio = slow;
            var g = prio / (1 + prio);                // Wiener gain
            prevGain[k] = g;
            prevPost[k] = post;
            var fl = floorBins[k];
            gain[k] = g > fl ? g : fl;
        }
    }
}

// Ratio of true mean noise power to what the fall-fast/rise-slow tracker
// settles at on stationary noise. Measured with: node test.js <this file> calibrate
SpectralNR.BIAS = 1.57;
SpectralNR.BIAS_BEACON = 1.99;
// How far a slow-averaged bin must stand above the noise before the beacon
// profile opens it. Lower digs deeper but leaves more faint steady tones.
SpectralNR.BEACON_THRESHOLD = 0.4;


// ---------------------------------------------------------------------------
// Voice (AI) engine: RNNoise 0.2 (xiph.org, BSD), compiled to WebAssembly as
// rnnoise.wasm. Speech-only: it keeps voices and removes everything else,
// including CW and carriers, so the plugin only offers it in SSB and AM.
// RNNoise works on 10 ms frames at 48 kHz; other rates are resampled.
// ---------------------------------------------------------------------------

// Streaming cubic (Catmull-Rom) resampler, mono. Radio audio is narrow, so
// this is clean enough between 44.1, 48 and 96 kHz.
// ---------------------------------------------------------------------------
// Zero-beat support: keeps the last ~0.7 s of audio and, when asked, finds the
// strongest steady tone in it to a fraction of a hertz. Costs nothing until a
// measurement is requested.
// ---------------------------------------------------------------------------
class ToneMeter {
    constructor(sampleRate, size) {
        if (!size) { size = 1024; while (size < sampleRate * 0.6) size <<= 1; }
        this.sampleRate = sampleRate;
        this.size = size;
        this.ring = new Float32Array(size);
        this.pos = 0;
        this.filled = 0;
        this.fft = null;
    }

    push(x, n) {
        var ring = this.ring, size = this.size, pos = this.pos;
        for (var i = 0; i < n; i++) { ring[pos] = x[i]; if (++pos === size) pos = 0; }
        this.pos = pos;
        if (this.filled < size) this.filled = Math.min(size, this.filled + n);
    }

    // Strongest tone between lo and hi (Hz). Returns { hz, snrDb } where snrDb
    // is the peak over the median level in that range, or null when there is
    // not enough audio yet or the range is empty.
    measure(lo, hi) {
        var n = this.size, i;
        if (this.filled < n) return null;
        if (!this.fft) {
            this.fft = new FFT(n);
            this.re = new Float64Array(n);
            this.im = new Float64Array(n);
            this.win = new Float64Array(n);
            for (i = 0; i < n; i++) this.win[i] = 0.5 - 0.5 * Math.cos(2 * Math.PI * i / n);
        }
        var re = this.re, im = this.im, ring = this.ring, pos = this.pos, win = this.win;
        for (i = 0; i < n; i++) { re[i] = ring[(pos + i) % n] * win[i]; im[i] = 0; }
        this.fft.transform(re, im, false);
        var hz = this.sampleRate / n;
        var k0 = Math.max(2, Math.ceil(lo / hz)), k1 = Math.min(n / 2 - 2, Math.floor(hi / hz));
        if (k1 - k0 < 8) return null;
        var power = new Float64Array(k1 - k0 + 1), best = -1, bestP = 0;
        for (i = k0; i <= k1; i++) {
            var p = re[i] * re[i] + im[i] * im[i];
            power[i - k0] = p;
            if (p > bestP) { bestP = p; best = i; }
        }
        if (best < 0 || bestP <= 0) return null;
        // refine between bins with a parabola through the log of the peak and its neighbours
        var pw = function (k) { return Math.log(re[k] * re[k] + im[k] * im[k] + 1e-300); };
        var a = pw(best - 1), b = pw(best), c = pw(best + 1), den = a - 2 * b + c;
        var delta = den < 0 ? 0.5 * (a - c) / den : 0;
        if (delta > 0.5) delta = 0.5; else if (delta < -0.5) delta = -0.5;
        var sorted = Array.prototype.slice.call(power).sort(function (x, y) { return x - y; });
        var median = sorted[sorted.length >> 1] || 1e-300;
        var found = { hz: (best + delta) * hz, snrDb: 10 * Math.log10(bestP / median) };

        // Is it a carrier, or a note in a voice or in music? A carrier is one
        // sharp line that stays put. A voice harmonic is smeared over many
        // hertz and moves from one moment to the next.
        // 1. sharp: the peak bin against the average of the bins 4 to 20 Hz either side
        var near = 0, count = 0, from = Math.max(3, Math.round(4 / hz)), to = Math.max(from + 4, Math.round(20 / hz));
        for (i = from; i <= to; i++) {
            if (best - i > 0) { near += re[best - i] * re[best - i] + im[best - i] * im[best - i]; count++; }
            if (best + i < n / 2) { near += re[best + i] * re[best + i] + im[best + i] * im[best + i]; count++; }
        }
        found.sharpDb = 10 * Math.log10(bestP / (near / Math.max(1, count) + 1e-300));
        // 2. stays put: the first and second half of the window agree on where it is
        var first = this.halfPeak(0, found.hz), second = this.halfPeak(n >> 1, found.hz);
        found.driftHz = first === null || second === null ? Infinity : Math.abs(first - second);
        found.steady = found.sharpDb >= 12 && found.driftHz <= 2.5;
        return found;
    }

    // Frequency of the strongest line within 25 Hz of `near`, in the half of
    // the window that starts `start` samples in. null if nothing stands out.
    halfPeak(start, near) {
        var n = this.size >> 1, i;
        if (!this.halfFft) {
            this.halfFft = new FFT(n);
            this.hre = new Float64Array(n);
            this.him = new Float64Array(n);
        }
        var re = this.hre, im = this.him, ring = this.ring, size = this.size, pos = this.pos;
        for (i = 0; i < n; i++) {
            re[i] = ring[(pos + start + i) % size] * (0.5 - 0.5 * Math.cos(2 * Math.PI * i / n));
            im[i] = 0;
        }
        this.halfFft.transform(re, im, false);
        var hz = this.sampleRate / n;
        var k0 = Math.max(2, Math.floor((near - 25) / hz)), k1 = Math.min(n / 2 - 2, Math.ceil((near + 25) / hz));
        var best = -1, bestP = 0, total = 0;
        for (i = k0; i <= k1; i++) {
            var p = re[i] * re[i] + im[i] * im[i];
            total += p;
            if (p > bestP) { bestP = p; best = i; }
        }
        // the line should hold a good share of what is in this small stretch
        if (best < 0 || bestP <= 0 || bestP < 0.25 * total) return null;
        var pw = function (k) { return Math.log(re[k] * re[k] + im[k] * im[k] + 1e-300); };
        var a = pw(best - 1), b = pw(best), c = pw(best + 1), den = a - 2 * b + c;
        var delta = den < 0 ? 0.5 * (a - c) / den : 0;
        if (delta > 0.5) delta = 0.5; else if (delta < -0.5) delta = -0.5;
        return (best + delta) * hz;
    }
}

class Resampler {
    constructor(from, to) {
        this.identity = from === to;
        this.step = from / to;
        this.pos = 0;
        this.h0 = this.h1 = this.h2 = this.h3 = 0;
    }
    // Feed one input sample; calls emit(y) for each output sample it completes.
    push(x, emit) {
        if (this.identity) { emit(x); return; }
        this.h0 = this.h1; this.h1 = this.h2; this.h2 = this.h3; this.h3 = x;
        var p0 = this.h0, p1 = this.h1, p2 = this.h2, p3 = this.h3;
        while (this.pos < 1) {
            var t = this.pos;
            emit(p1 + 0.5 * t * (p2 - p0 + t * (2 * p0 - 5 * p1 + 4 * p2 - p3 + t * (3 * (p1 - p2) + p3 - p0))));
            this.pos += this.step;
        }
        this.pos -= 1;
    }
}

class VoiceNR {
    constructor(module, sampleRate) {
        // The module needs no host functions for normal operation; stub
        // whatever WASI imports the C library pulled in.
        var imports = {};
        WebAssembly.Module.imports(module).forEach(function (imp) {
            if (imp.kind !== 'function') return;
            (imports[imp.module] = imports[imp.module] || {})[imp.name] = function () { return 0; };
        });
        var e = new WebAssembly.Instance(module, imports).exports;
        if (e._initialize) e._initialize();
        if (!e.k_init()) throw new Error('RNNoise could not start');
        this.e = e;
        this.frame = e.k_frame();
        this.inPtr = e.k_in() >> 2;
        this.outPtr = e.k_out() >> 2;
        this.sampleRate = sampleRate;
        this.up = new Resampler(sampleRate, 48000);
        this.down = new Resampler(48000, sampleRate);
        // dry copy at 48 kHz, delayed to line up with RNNoise's output
        this.delay = VoiceNR.DELAY;
        this.dryRing = new Float32Array(4096);
        this.dryPos = 0;
        this.frameBuf = new Float32Array(this.frame);
        this.fill = 0;
        // output queue at the context rate; pre-filled so a whole frame can
        // be computed before the first samples are needed
        this.q = new Float32Array(16384);
        this.qr = 0;
        this.qw = Math.ceil(this.frame * sampleRate / 48000) + 8;
        this.mix = 1;
        this.bypass = false;
        this.vad = 0;
        var self = this;
        this._toFrame = function (y) { self.addSample(y); };
        this._toQueue = function (y) { self.q[self.qw & 16383] = y; self.qw++; };
    }

    reset() {
        this.e.k_reset();
        this.dryRing.fill(0); this.fill = 0;
        this.qr = 0; this.qw = Math.ceil(this.frame * this.sampleRate / 48000) + 8; this.q.fill(0);
    }

    addSample(x) {
        this.dryRing[this.dryPos & 4095] = x;
        this.dryPos++;
        this.frameBuf[this.fill++] = x;
        if (this.fill < this.frame) return;
        this.fill = 0;
        var heap = new Float32Array(this.e.memory.buffer), n = this.frame, i;
        for (i = 0; i < n; i++) heap[this.inPtr + i] = this.frameBuf[i] * 32768;
        this.vad = this.e.k_process();
        heap = new Float32Array(this.e.memory.buffer);
        var mix = this.bypass ? 0 : this.mix, start = this.dryPos - n - this.delay;
        for (i = 0; i < n; i++) {
            var wet = heap[this.outPtr + i] / 32768;
            var dry = this.dryRing[(start + i) & 4095];
            this.down.push(mix * wet + (1 - mix) * dry, this._toQueue);
        }
    }

    // mono in, mono out, `length` samples
    process(input, output, length) {
        for (var i = 0; i < length; i++) this.up.push(input[i], this._toFrame);
        for (i = 0; i < length; i++) {
            output[i] = this.qr < this.qw ? this.q[this.qr & 16383] : 0;
            if (this.qr < this.qw) this.qr++;
        }
        // keep the indices small
        if (this.qr > 1 << 30) { this.qw -= this.qr; this.qr = 0; }
    }
}
// RNNoise 0.2's own delay at 48 kHz: one frame of overlap plus one frame of
// look-ahead. Measured by cross-correlating its output with the input.
VoiceNR.DELAY = 960;

// ---------------------------------------------------------------------------
// Audio worklet wrapper
// ---------------------------------------------------------------------------
if (typeof AudioWorkletProcessor !== 'undefined') {
    class K2aamNrProcessor extends AudioWorkletProcessor {
        constructor(options) {
            super(options);
            this.state = { enabled: false, strength: 0.5, notch: false, profile: 'normal', tilt: 0, bypass: false };
            this.tuned = {};
            this.meter = new ToneMeter(sampleRate);
            this.build();
            this.update((options && options.processorOptions) || {});
            this.port.onmessage = (m) => this.update(m.data || {});
        }

        build() {
            this.nr = new SpectralNR(sampleRate, this.state.profile === 'beacon' ? 'beacon' : 'normal');
            for (var key in this.tuned) this.nr[key] = this.tuned[key];
            this.nr.setStrength(this.state.strength);
            this.nr.nrOn = this.state.enabled;
            this.nr.notchOn = this.state.notch;
            this.nr.setTilt(this.state.tilt);
            this.nr.bypass = this.state.bypass;
            this.voiceSettings();
        }

        voiceSettings() {
            var st = this.state;
            if (this.voice) {
                this.voice.mix = 0.4 + 0.6 * st.strength;   // strength blends in the original
                this.voice.bypass = st.bypass;
            }
            // while the voice engine runs, the spectral NR only does the notch
            if (this.nr) this.nr.nrOn = st.enabled && !this.voiceActive();
        }

        voiceActive() {
            return !!this.voice && this.state.enabled && this.state.profile === 'voice';
        }

        update(d) {
            var st = this.state, wasActive = st.enabled || st.notch;
            if (d.rnnoise) {
                try {
                    this.voice = new VoiceNR(d.rnnoise, sampleRate);
                    this.port.postMessage({ voiceReady: true });
                } catch (e) {
                    this.voice = null;
                    this.port.postMessage({ voiceError: String(e && e.message || e) });
                }
            }
            if (d.measure) {
                var m = d.measure, found = null;
                try { found = this.meter.measure(Number(m.lo) || 0, Number(m.hi) || 0); } catch (e) { found = null; }
                this.port.postMessage({ measured: { id: m.id, found: found } });
                return;
            }
            if (d.tune) {
                // live tuning from the browser console, see README
                var ok = ['ddAlphaBase', 'ddAlphaSlope', 'steadyThreshold', 'steadyClamp',
                          'capFactor', 'bias', 'notchMargin', 'notchDepth'];
                for (var key in d.tune) {
                    if (ok.indexOf(key) >= 0 && typeof d.tune[key] === 'number') {
                        this.tuned[key] = this.nr[key] = d.tune[key];
                    }
                }
                this.nr.setStrength(st.strength);
            }
            if (typeof d.strength === 'number') { st.strength = d.strength; this.nr.setStrength(d.strength); }
            if (typeof d.enabled === 'boolean') st.enabled = d.enabled;
            if (typeof d.notch === 'boolean') st.notch = d.notch;
            if (typeof d.tilt === 'number') { st.tilt = d.tilt; this.nr.setTilt(d.tilt); }
            if (typeof d.bypass === 'boolean') { st.bypass = d.bypass; this.nr.bypass = d.bypass; }
            if ((d.profile === 'normal' || d.profile === 'beacon' || d.profile === 'voice') && d.profile !== st.profile) {
                var wasBeacon = st.profile === 'beacon';
                st.profile = d.profile;
                if (wasBeacon !== (st.profile === 'beacon')) this.build();
                if (this.voice && st.profile === 'voice') this.voice.reset();
            }
            // start clean when switching in, so stale audio is not replayed
            if (!wasActive && (st.enabled || st.notch)) this.nr.reset();
            this.nr.nrOn = st.enabled;
            this.nr.notchOn = st.notch;
            this.voiceSettings();
        }

        process(inputs, outputs) {
            var input = inputs[0], output = outputs[0];
            if (!input || !input.length) return true;   // nothing connected
            var inL = input[0], inR = input.length > 1 ? input[1] : null;
            var outL = output[0], outR = output.length > 1 ? output[1] : null;
            var n = inL.length, i;

            this.meter.push(inL, n);   // raw audio, before any NR, for zero-beat
            if (!this.state.enabled && !this.state.notch) {
                outL.set(inL);
                if (outR) outR.set(inR || inL);
                return true;
            }

            // OpenWebRX+ sends mono audio as two identical channels.
            // Process it once and copy, to halve the work.
            var stereo = false;
            if (inR && outR) {
                for (i = 0; i < n; i++) if (inL[i] !== inR[i]) { stereo = true; break; }
            }
            if (this.voiceActive()) {
                // mono speech path: RNNoise, then the spectral stage for the notch
                if (!this.tmp || this.tmp.length < n) this.tmp = new Float32Array(n);
                this.voice.process(inL, this.tmp, n);
                if (this.state.notch) this.nr.process(this.tmp, null, outL, null, n);
                else outL.set(this.tmp.subarray(0, n));
                if (outR) outR.set(outL);
            } else if (stereo) {
                this.nr.process(inL, inR, outL, outR, n);
            } else {
                this.nr.process(inL, null, outL, null, n);
                if (outR) outR.set(outL);
            }
            return true;
        }
    }

    registerProcessor('k2aam-nr-processor', K2aamNrProcessor);
}

if (typeof module !== 'undefined' && module.exports) {
    module.exports = { SpectralNR: SpectralNR, FFT: FFT, VoiceNR: VoiceNR, Resampler: Resampler, ToneMeter: ToneMeter };
}
