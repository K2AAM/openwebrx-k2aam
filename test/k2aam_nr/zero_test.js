// Offline tests for the zero-beat tone meter in the K2AAM NR worklet.
// Usage: node test/k2aam_nr/zero_test.js htdocs/plugins/receiver/k2aam_nr/k2aam_nr_worklet.js
'use strict';
const path = require('path');
const { ToneMeter } = require(path.resolve(process.argv[2]));

let seed = 4242;
function rnd() { seed = (seed * 1664525 + 1013904223) >>> 0; return (seed + 0.5) / 4294967296; }
function gauss() { return Math.sqrt(-2 * Math.log(rnd())) * Math.cos(2 * Math.PI * rnd()); }

let passed = 0, failed = 0;
function check(name, ok, detail) {
    if (ok) passed++; else failed++;
    console.log((ok ? 'ok    ' : 'FAIL  ') + name + (detail ? '  (' + detail + ')' : ''));
}

// feed in 128-sample blocks, the way the audio thread does
function feed(meter, signal) {
    for (let i = 0; i + 128 <= signal.length; i += 128) meter.push(signal.subarray(i, i + 128), 128);
}
function make(fs, seconds, fn) {
    const x = new Float32Array(Math.floor(fs * seconds / 128) * 128);
    for (let i = 0; i < x.length; i++) x[i] = fn(i / fs, i);
    return x;
}

for (const fs of [48000, 44100, 12000]) {
    for (const f of [437.3, 800.0, 812.6, 1499.05, 2750.4]) {
        const m = new ToneMeter(fs);
        feed(m, make(fs, 1.5, (t) => 0.1 * Math.sin(2 * Math.PI * f * t + 1) + 0.03 * gauss()));
        const r = m.measure(100, 3000);
        check(`${fs} Hz: ${f} Hz tone in noise`, r && Math.abs(r.hz - f) < 0.3 && r.snrDb > 30, r && `read ${r.hz.toFixed(2)}, ${r.snrDb.toFixed(0)} dB`);
    }
}

{   // weak carrier: 15 dB below the noise in a 2.7 kHz bandwidth
    const fs = 48000, m = new ToneMeter(fs);
    const noiseRms = 0.1, perRootHz = noiseRms / Math.sqrt(24000), inBand = perRootHz * Math.sqrt(2700);
    const amp = inBand * Math.pow(10, -15 / 20) * Math.SQRT2;
    feed(m, make(fs, 1.5, (t) => amp * Math.sin(2 * Math.PI * 1234.5 * t) + noiseRms * gauss()));
    const r = m.measure(300, 3000);
    check('carrier 15 dB under the noise is found', r && Math.abs(r.hz - 1234.5) < 1 && r.snrDb >= 16, r && `read ${r.hz.toFixed(2)}, ${r.snrDb.toFixed(1)} dB`);
}
{   // noise alone must stay under the acceptance threshold of 16 dB, many times over
    let worst = 0;
    for (let trial = 0; trial < 40; trial++) {
        const m = new ToneMeter(48000);
        feed(m, make(48000, 0.8, () => 0.1 * gauss()));
        worst = Math.max(worst, m.measure(100, 3000).snrDb);
    }
    check('noise alone never looks like a carrier', worst < 16, `highest of 40 trials ${worst.toFixed(1)} dB`);
}
{   // keyed CW: 20 wpm dots, the tone is there half the time
    const fs = 48000, m = new ToneMeter(fs), dot = 0.06;
    feed(m, make(fs, 1.5, (t) => (Math.floor(t / dot) % 2 ? 0 : 0.1 * Math.sin(2 * Math.PI * 786.4 * t)) + 0.01 * gauss()));
    const r = m.measure(600, 1000);
    check('keyed CW reads its carrier', r && Math.abs(r.hz - 786.4) < 1, r && `read ${r.hz.toFixed(2)}`);
}
{   // NDB heard in USB: carrier plus weaker 1020 Hz ident sideband; the carrier wins
    const fs = 48000, m = new ToneMeter(fs);
    feed(m, make(fs, 1.5, (t) => 0.1 * Math.sin(2 * Math.PI * 600 * t) + 0.04 * Math.sin(2 * Math.PI * 1620 * t) + 0.01 * gauss()));
    const r = m.measure(300, 3000);
    check('beacon carrier is chosen over its ident sideband', r && Math.abs(r.hz - 600) < 0.5, r && `read ${r.hz.toFixed(2)}`);
}
{   // range is respected, and too little audio gives no answer
    const fs = 48000, m = new ToneMeter(fs);
    feed(m, make(fs, 1.5, (t) => 0.1 * Math.sin(2 * Math.PI * 500 * t) + 0.02 * Math.sin(2 * Math.PI * 820 * t) + 0.001 * gauss()));
    const r = m.measure(700, 900);
    check('only looks inside the range it is given', r && Math.abs(r.hz - 820) < 0.5, r && `read ${r.hz.toFixed(2)}`);
    const young = new ToneMeter(fs);
    feed(young, make(fs, 0.2, (t) => Math.sin(2 * Math.PI * 500 * t)));
    check('no answer before enough audio has arrived', young.measure(100, 3000) === null);
    check('no answer for an empty range', m.measure(800, 802) === null);
}
{   // the measurement uses the newest audio: an old tone is forgotten
    const fs = 48000, m = new ToneMeter(fs);
    feed(m, make(fs, 1.0, (t) => 0.1 * Math.sin(2 * Math.PI * 900 * t)));
    feed(m, make(fs, 1.0, (t) => 0.1 * Math.sin(2 * Math.PI * 650 * t)));
    const r = m.measure(100, 3000);
    check('reads the latest audio, not what came before', r && Math.abs(r.hz - 650) < 0.5, r && `read ${r.hz.toFixed(2)}`);
}
// A rough voice: harmonics of a pitch that glides and wobbles, in syllables.
function voice(fs, seconds, level, f0a, f0b) {
    let phase = 0;
    return make(fs, seconds, (t) => {
        const f0 = f0a + (f0b - f0a) * (t / seconds) + 3 * Math.sin(2 * Math.PI * 5.5 * t);
        phase += 2 * Math.PI * f0 / fs;
        const syllable = 0.55 + 0.45 * Math.sin(2 * Math.PI * 3.1 * t);
        let x = 0;
        for (let h = 2; h <= 22; h++) x += Math.sin(h * phase) / (1 + Math.abs(h * f0 - 700) / 500);   // formant near 700 Hz
        return level * syllable * x + 0.002 * gauss();
    });
}
{   // carrier or voice?
    const fs = 48000;
    let m = new ToneMeter(fs);
    feed(m, make(fs, 1.5, (t) => 0.1 * Math.sin(2 * Math.PI * 1234.5 * t) + 0.03 * gauss()));
    let r = m.measure(300, 3000);
    check('a carrier counts as steady', r && r.steady, r && `sharp ${r.sharpDb.toFixed(0)} dB, drift ${r.driftHz.toFixed(2)} Hz`);

    let wrong = 0, loudest = 0;
    for (const [a, b] of [[110, 135], [180, 150], [125, 126], [220, 205], [95, 110], [140, 141]]) {
        m = new ToneMeter(fs);
        feed(m, voice(fs, 1.6, 0.05, a, b));
        r = m.measure(300, 3000);
        if (r && r.snrDb > loudest) loudest = r.snrDb;
        if (r && r.steady) wrong++;
    }
    check('a voice is never taken for a carrier', wrong === 0, `0 of 6 voices; their strongest note stood ${loudest.toFixed(0)} dB out, which the old test would have accepted`);

    m = new ToneMeter(fs);
    const speech = voice(fs, 1.6, 0.03, 120, 132);
    feed(m, speech.map((x, i) => x + 0.1 * Math.sin(2 * Math.PI * 1810.3 * i / fs)));
    r = m.measure(300, 3000);
    check('a carrier under a voice is still found and steady', r && r.steady && Math.abs(r.hz - 1810.3) < 0.5, r && `read ${r.hz.toFixed(2)}`);

    // weak carrier: only just above the acceptance level, must still pass the carrier test
    m = new ToneMeter(fs);
    const noiseRms = 0.1, inBand = noiseRms / Math.sqrt(24000) * Math.sqrt(2700), amp = inBand * Math.pow(10, -13 / 20) * Math.SQRT2;
    feed(m, make(fs, 1.5, (t) => amp * Math.sin(2 * Math.PI * 950.2 * t) + noiseRms * gauss()));
    r = m.measure(300, 3000);
    check('a weak carrier still counts as steady', r && r.steady && r.snrDb >= 16, r && `${r.snrDb.toFixed(1)} dB out, sharp ${r.sharpDb.toFixed(0)} dB, drift ${r.driftHz.toFixed(2)} Hz`);

    // a carrier that drifts 15 Hz a second (a cheap oscillator warming up) is not steady
    let ph = 0; m = new ToneMeter(fs);
    feed(m, make(fs, 1.5, (t) => { ph += 2 * Math.PI * (900 + 15 * t) / fs; return 0.1 * Math.sin(ph) + 0.01 * gauss(); }));
    r = m.measure(300, 3000);
    check('a fast-drifting tone is reported as not steady', r && !r.steady, r && `drift ${r.driftHz.toFixed(1)} Hz`);
}
{   // cost of one measurement
    const m = new ToneMeter(48000);
    feed(m, make(48000, 1.0, () => gauss()));
    m.measure(100, 3000);
    const t0 = process.hrtime.bigint(); for (let i = 0; i < 20; i++) m.measure(100, 3000);
    const ms = Number(process.hrtime.bigint() - t0) / 1e6 / 20;
    check('one measurement is quick', ms < 20, `${ms.toFixed(1)} ms`);
}
console.log(`\n${passed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
