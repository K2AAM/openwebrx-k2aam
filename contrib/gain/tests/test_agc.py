"""Each listener's own AGC, measured with the real audio library. Skipped where it is not installed."""
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
try:
    import numpy as np
    from pycsdr.modules import Buffer
    from pycsdr.types import AgcProfile, Format
    from csdr.chain.analog import Am, ListenerAgc, NFm, SAm, Ssb
    if not isinstance(AgcProfile.SLOW, AgcProfile):
        raise ImportError
except (ImportError, TypeError):
    np = None


@unittest.skipIf(np is None, "needs pycsdr and numpy")
class AgcTests(unittest.TestCase):
    def play(self, chain, *steps):
        """One second of a tone per step (level, what to do first); the peak level in each tenth."""
        source, out = Buffer(Format.COMPLEX_FLOAT), Buffer(Format.FLOAT)
        chain.setReader(source.getReader())
        chain.setWriter(out)
        reader, got, result = out.getReader(), [], []
        threading.Thread(target=lambda: [got.append(np.frombuffer(bytes(d), np.float32)) for d in iter(reader.read, None)], daemon=True).start()
        for level, action in steps:
            if action:
                action()
            mark = sum(map(len, got))
            tone = (level * np.exp(2j * np.pi * 700 * np.arange(12000) / 12000)).astype(np.complex64)
            for k in range(0, 12000, 600):
                source.write(tone[k:k + 600].tobytes())
                time.sleep(0.002)
            time.sleep(0.1)
            heard = np.concatenate(got)[mark:]
            result.append([float(np.abs(heard[a:a + 1000]).max()) for a in range(0, 11000, 1200)])
        reader.stop()
        chain.stop()
        return result

    def test_speeds_differ(self):
        after = {}
        for name in ("SLOW", "MID", "FAST"):
            chain = Ssb(AgcProfile.SLOW)
            after[name] = self.play(chain, (0.01, lambda: chain.setAgc(AgcProfile[name])))[0]
        self.assertLess(after["SLOW"][-1], 0.1)
        self.assertGreater(after["MID"][-1], 0.4)
        self.assertLess(after["MID"][4], 0.4)
        self.assertGreater(after["FAST"][4], 0.7)

    def test_off_is_a_fixed_gain_and_can_be_left(self):
        chain = Ssb(AgcProfile.FAST)
        strong, weak, again, fast = self.play(
            chain, (0.01, lambda: chain.setAgc(None, 50)), (0.001, None), (0.01, lambda: chain.setAgc(None, 20)),
            (0.01, lambda: chain.setAgc(AgcProfile.FAST)))
        self.assertAlmostEqual(strong[5], 0.5, 2)
        self.assertAlmostEqual(weak[5], 0.05, 2)
        self.assertAlmostEqual(again[5], 0.2, 2)
        self.assertGreater(fast[-1], 0.7)

    def test_only_modes_that_have_one(self):
        self.assertTrue(all(issubclass(c, ListenerAgc) for c in (Am, SAm, Ssb)))
        self.assertFalse(issubclass(NFm, ListenerAgc))


if __name__ == "__main__":
    unittest.main()
