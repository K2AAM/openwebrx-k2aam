#!/usr/bin/env python3
"""Tests for the K2AAM noise blanker, in a real pycsdr receive chain.

    python3 test/k2aam_nb/test_noiseblanker.py

Needs pycsdr and NumPy (both are on any receiver running the fork). The signals
are synthetic: a weak carrier in noise at 2 MS/s with impulses added.
"""
import os
import sys
import threading
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

from pycsdr.modules import Buffer  # noqa: E402
from pycsdr.types import Format  # noqa: E402
from csdr.chain.selector import Selector  # noqa: E402
from csdr.module.noiseblanker import BlankerCore, NoiseBlanker  # noqa: E402

RATE = 2_000_000
OUT = 12_000
OFFSET = 200_000
TONE = 700            # Hz above the tuned frequency
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
    print("%s  %s%s" % ("PASS" if ok else "FAIL", name, ("  " + detail) if detail else ""))


def db(x):
    return 10 * np.log10(max(x, 1e-30))


def make_signal(seconds, impulses, rng):
    """Noise + a weak carrier 700 Hz above the tuned frequency + impulse noise."""
    n = int(seconds * RATE)
    t = np.arange(n) / RATE
    x = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) * (0.01 / np.sqrt(2))
    # carrier 20 dB below the wideband noise: after the 2.7 kHz channel filter it stands ~9 dB above
    x += 0.001 * np.exp(2j * np.pi * (OFFSET + TONE) * t)
    if impulses == "dense":      # switching noise: 2% of samples, random positions
        pos = rng.choice(n, size=n // 50, replace=False)
        x[pos] += 0.3 * np.exp(2j * np.pi * rng.random(len(pos)))
    elif impulses == "sparse":   # power-line style: 120 per second, a few samples each
        for start in np.arange(0, n - 10, RATE // 120) + rng.integers(0, 50):
            x[start:start + 3] += 2.0 * np.exp(2j * np.pi * rng.random())
    return x.astype(np.complex64)


class Rig:
    """A Selector between two buffers, with a thread collecting the output."""

    def __init__(self, squelch=False):
        self.source = Buffer(Format.COMPLEX_FLOAT)
        self.sink = Buffer(Format.COMPLEX_FLOAT)
        self.selector = Selector(RATE, OUT, withSquelch=squelch)
        if squelch:
            self.selector.setSquelchLevel(-150)
        self.selector.setFrequencyOffset(OFFSET)
        self.selector.setBandpass(300, 3000)
        self.selector.setReader(self.source.getReader())
        self.selector.setWriter(self.sink)
        self.reader = self.sink.getReader()
        self.chunks = []
        self.count = 0
        self.thread = threading.Thread(target=self._collect, daemon=True)
        self.thread.start()

    def _collect(self):
        while True:
            data = self.reader.read()
            if data is None:
                return
            block = np.frombuffer(data, dtype=np.complex64).copy()
            self.chunks.append(block)
            self.count += len(block)

    def feed(self, x, pace=0.004):
        for i in range(0, len(x), 65536):
            self.source.write(x[i:i + 65536].tobytes())
            time.sleep(pace)

    def settle(self):
        last = -1
        while last != self.count:
            last = self.count
            time.sleep(0.3)

    def take(self):
        self.settle()
        out = np.concatenate(self.chunks) if self.chunks else np.zeros(0, dtype=np.complex64)
        self.chunks = []
        return out

    def order(self):
        return [type(w).__name__ for w in self.selector.workers]

    def close(self):
        self.selector.stop()
        self.reader.stop()


def channel_snr(y):
    """Carrier power over everything else, in the filtered channel."""
    y = y[OUT // 2:]                      # skip the filters settling
    t = np.arange(len(y)) / OUT
    tone = abs(np.mean(y * np.exp(-2j * np.pi * TONE * t))) ** 2
    total = float(np.mean(abs(y) ** 2))
    return db(tone / max(total - tone, 1e-30))


def run_case(impulses, mode, threshold=12.0):
    rng = np.random.default_rng(42)
    rig = Rig()
    rig.selector.setNoiseBlanker(mode, threshold)
    rig.feed(make_signal(3.0, impulses, rng))
    y = rig.take()
    stats = rig.selector.noiseBlanker.getStats() if rig.selector.noiseBlanker else None
    rig.close()
    return channel_snr(y), len(y), stats


print("== the blanker on its own")
rng = np.random.default_rng(1)
clean = ((rng.standard_normal(1_000_000) + 1j * rng.standard_normal(1_000_000)) * 0.007).astype(np.complex64)
core = BlankerCore(12)
out = core.process(clean)
stats = core.getStats()
check("leaves plain noise alone", stats["blanked"] / len(clean) < 1e-3 and abs(db(np.mean(abs(out) ** 2) / np.mean(abs(clean) ** 2))) < 0.01,
      "%.4f%% of samples touched" % (100 * stats["blanked"] / len(clean)))
dirty = clean.copy()
pos = rng.choice(len(dirty), size=len(dirty) // 50, replace=False)
dirty[pos] += 0.3
core = BlankerCore(12)
out = core.process(dirty)
check("removes dense impulses", db(np.mean(abs(out) ** 2) / np.mean(abs(clean) ** 2)) < 0.5,
      "%.1f dB above clean before, %.2f dB after" % (db(np.mean(abs(dirty) ** 2) / np.mean(abs(clean) ** 2)), db(np.mean(abs(out) ** 2) / np.mean(abs(clean) ** 2))))
overload = clean.copy()
overload[::3] += 1.0
core = BlankerCore(12)
check("passes an overloaded block untouched", core.process(overload) is overload and core.getStats()["skipped_blocks"] == 1)
carriers = clean + (0.5 * np.exp(2j * np.pi * 0.01 * np.arange(len(clean))) + 0.5 * np.exp(2j * np.pi * 0.013 * np.arange(len(clean)))).astype(np.complex64)
core = BlankerCore(12)
core.process(carriers)
check("does not touch strong steady carriers", core.getStats()["blanked"] == 0)
for block in ([1 + 0j], [0j, 5 + 0j, 0j], [0j] * 10, []):
    z = BlankerCore(12).process(np.array(block, dtype=np.complex64))
    assert len(z) == len(block)
check("copes with tiny, silent and empty blocks", True)

print("== in the receive chain, 2 MS/s down to a 12 kHz channel")
base, n_base, _ = run_case("none", 0)
check("baseline: carrier is visible without impulses", base > 5, "channel SNR %.1f dB" % base)
for kind in ("dense", "sparse"):
    off, _, _ = run_case(kind, 0)
    channel, n1, s1 = run_case(kind, 1)
    wide, n2, s2 = run_case(kind, 2)
    print("      %s impulses: off %.1f dB, channel NB %.1f dB, wide NB %.1f dB (clean %.1f dB)" % (kind, off, channel, wide, base))
    check("%s impulses: they do damage with NB off" % kind, off < base - 6)
    check("%s impulses: wide NB restores the channel" % kind, wide > base - 1.5, "%.1f dB of %.1f dB" % (wide, base))
    if kind == "sparse":
        check("sparse impulses: channel NB helps", channel > off + 6, "%.1f dB -> %.1f dB" % (off, channel))
    check("%s impulses: output length unchanged by NB" % kind, abs(n1 - n_base) < OUT // 10 and abs(n2 - n_base) < OUT // 10)
clean_wide, _, stats = run_case("none", 2)
check("wide NB costs nothing on a clean band", abs(clean_wide - base) < 0.5, "%.1f dB vs %.1f dB" % (clean_wide, base))

print("== switching while running")
rng = np.random.default_rng(7)
rig = Rig(squelch=True)
x = make_signal(1.0, "dense", rng)
flow = True
orders = {}
for label, mode in (("wide", 2), ("channel", 1), ("off", 0), ("channel", 1), ("wide", 2), ("off", 0), ("wide", 2)):
    rig.selector.setNoiseBlanker(mode, 12)
    orders[label] = rig.order()
    before = rig.count
    rig.feed(x)
    rig.settle()
    produced = rig.count - before
    if produced < 0.8 * OUT:
        flow = False
        print("      after switching to %s only %d samples came out" % (label, produced))
check("audio keeps flowing through every switch", flow)
check("wide NB sits in front of the shift", orders["wide"][:3] == ["NoiseBlanker", "Shift", "Decimator"], str(orders["wide"]))
check("channel NB sits between decimation and the channel filter", orders["channel"][:4] == ["Shift", "Decimator", "NoiseBlanker", "Bandpass"], str(orders["channel"]))
check("off restores the original chain", orders["off"] == ["Shift", "Decimator", "Bandpass", "Squelch"], str(orders["off"]))
# the channel filter being rebuilt while a blanker is in place
rig.selector.setNoiseBlanker(1, 12)
rig.selector.setBandpass(None, None)
rig.selector.setBandpass(300, 2700)
check("channel filter is re-inserted after the channel NB", rig.order()[:4] == ["Shift", "Decimator", "NoiseBlanker", "Bandpass"], str(rig.order()))
rig.selector.setNoiseBlanker(2, 12)
rig.selector.setBandpass(None, None)
rig.selector.setBandpass(300, 2700)
check("channel filter is re-inserted correctly with the wide NB", rig.order()[:4] == ["NoiseBlanker", "Shift", "Decimator", "Bandpass"], str(rig.order()))
rig.selector.setOutputRate(48000)
rig.selector.setOutputRate(OUT)
before = rig.count
rig.feed(x)
rig.settle()
check("still flowing after rate and filter changes", rig.count - before > 0.8 * OUT)
threads_before = sum(1 for t in threading.enumerate() if t.name == "k2aam-noise-blanker")
started = time.monotonic()
rig.close()
time.sleep(0.3)
threads_after = sum(1 for t in threading.enumerate() if t.name == "k2aam-noise-blanker")
check("stops promptly and leaves no thread behind", time.monotonic() - started < 3 and threads_after == 0, "%d thread(s) before, %d after" % (threads_before, threads_after))

print("== cost")
rng = np.random.default_rng(3)
x = make_signal(4.0, "dense", rng)
blanker = NoiseBlanker(12, guard=2)
t0 = time.process_time()
core = blanker.core
for i in range(0, len(x), 32768):
    core.process(x[i:i + 32768])
cpu = time.process_time() - t0
check("wide NB CPU cost at 2 MS/s", cpu / 4.0 < 0.15, "%.1f%% of one core with impulses on 2%% of samples (this machine)" % (100 * cpu / 4.0))

print()
print("%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
