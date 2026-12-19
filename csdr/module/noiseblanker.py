"""K2AAM noise blanker: removes short impulses from the complex IQ stream.

A Python module for the receive chain, so it needs no change to csdr or pycsdr.
It can sit in two places in the Selector (see csdr/chain/selector.py):

  wide     at the very front, at the full SDR sample rate, before the channel
           is shifted and decimated. An impulse is one or two samples long
           there, so even fast switching noise can be cut out. A strong signal
           anywhere in the SDR's bandwidth raises the level impulses have to
           beat.
  channel  after decimation, before the channel filter. Sees only what is
           near the tuned signal. Good for slow impulse noise (power lines,
           electric fences, ignition), where pulses are far apart.

How it works, block by block:
  1. power of every sample; the block's median power is the reference
     (a median ignores the impulses themselves)
  2. samples more than `threshold` dB above that are impulses, together
     with `guard` samples either side
  3. each run of impulse samples is replaced by a straight line between the
     good samples around it
  4. if more than `max_fraction` of a block is flagged, that is not impulse
     noise (a strong signal, an overload), and the block passes untouched
"""
import logging
import threading
import time

from csdr.module import Module
from pycsdr.types import Format

try:
    import numpy as np
except ImportError:  # the blanker is simply unavailable without NumPy
    np = None

logger = logging.getLogger(__name__)


def available() -> bool:
    return np is not None


class BlankerCore:
    """The DSP, kept separate from the threading so it can be tested alone."""

    def __init__(self, threshold_db: float = 12.0, guard: int = 1, max_fraction: float = 0.3):
        self.setThreshold(threshold_db)
        self.guard = max(0, int(guard))
        self.max_fraction = max_fraction
        self.reference = None      # smoothed median power
        self.samples = 0           # statistics since the last getStats()
        self.blanked = 0
        self.skipped_blocks = 0

    def setThreshold(self, threshold_db: float) -> None:
        self.threshold_db = min(40.0, max(3.0, float(threshold_db)))
        self.ratio = 10.0 ** (self.threshold_db / 10.0)

    def getStats(self):
        stats = {
            "samples": self.samples,
            "blanked": self.blanked,
            "skipped_blocks": self.skipped_blocks,
        }
        self.samples = self.blanked = self.skipped_blocks = 0
        return stats

    def process(self, x):
        """x: complex64 array. Returns an array of the same length (x itself if untouched)."""
        n = len(x)
        if n == 0:
            return x
        self.samples += n
        pairs = x.view(np.float32).reshape(-1, 2)
        power = np.einsum("ij,ij->i", pairs, pairs)

        # Reference level: the median of this block, smoothed across blocks.
        # Very short blocks say little, so they lean on the running value.
        step = max(1, n // 4096)
        median = float(np.median(power[::step]))
        if self.reference is None or self.reference <= 0.0:
            self.reference = median
        else:
            weight = 0.2 if n >= 256 else 0.02
            self.reference += weight * (median - self.reference)
        if self.reference <= 0.0:
            return x

        bad = power > self.reference * self.ratio
        hits = int(np.count_nonzero(bad))
        if hits == 0:
            return x
        if self.guard:
            core = bad
            bad = core.copy()
            for g in range(1, self.guard + 1):
                bad[g:] |= core[:-g]
                bad[:-g] |= core[g:]
            hits = int(np.count_nonzero(bad))
        if hits > self.max_fraction * n:
            self.skipped_blocks += 1
            return x

        # Runs of flagged samples: [start, end)
        edges = np.diff(bad.view(np.int8), prepend=0, append=0)
        starts = np.flatnonzero(edges == 1)
        ends = np.flatnonzero(edges == -1)
        lengths = ends - starts
        # Good neighbours either side of each run; at a block edge use the one that exists.
        left = np.where(starts > 0, starts - 1, np.minimum(ends, n - 1))
        right = np.where(ends < n, ends, np.maximum(starts - 1, 0))
        a = x[left]
        b = x[right]
        # A run touching both edges would have no good neighbour at all, but
        # max_fraction has already ruled that out.
        index = np.flatnonzero(bad)
        run = np.repeat(np.arange(len(starts)), lengths)
        position = index - starts[run] + 1
        fraction = (position / (lengths[run] + 1)).astype(np.float32)
        y = x.copy()
        y[index] = a[run] + (b[run] - a[run]) * fraction
        self.blanked += hits
        return y


class NoiseBlanker(Module):
    """Chain module around BlankerCore.

    The chain may hand this module a new reader or writer at any time, and may
    take a reader away to give it to the next module. The worker thread
    therefore picks up self.reader / self.writer afresh on every pass. When a
    reader is taken away, the worker is woken out of it and the reader is made
    usable again (resume) before this module lets go.
    """

    def __init__(self, threshold_db: float = 12.0, guard: int = 1):
        super().__init__()
        if np is None:
            raise RuntimeError("the noise blanker needs NumPy (python3-numpy)")
        self.core = BlankerCore(threshold_db, guard)
        self.lock = threading.Lock()
        self.thread = None
        self.running = False
        self.reading = None        # the reader the worker is blocked in, if any
        self.failed = False

    def getInputFormat(self) -> Format:
        return Format.COMPLEX_FLOAT

    def getOutputFormat(self) -> Format:
        return Format.COMPLEX_FLOAT

    def setThreshold(self, threshold_db: float) -> None:
        self.core.setThreshold(threshold_db)

    def getStats(self):
        return self.core.getStats()

    def setReader(self, reader) -> None:
        with self.lock:
            old = self.reader
            if old is reader:
                return
            self.reader = reader
        self._letGo(old)
        self._checkStart()

    def setWriter(self, writer) -> None:
        with self.lock:
            self.writer = writer
        self._checkStart()

    def stop(self) -> None:
        with self.lock:
            self.running = False
            old = self.reader
            self.reader = None
            self.writer = None
            thread = self.thread
            self.thread = None
        self._letGo(old)
        if thread is not None and thread is not threading.current_thread():
            thread.join(2.0)

    def _letGo(self, reader) -> None:
        """Get the worker out of `reader`, then leave the reader usable for whoever has it next."""
        if reader is None:
            return
        try:
            reader.stop()
        except Exception:
            return
        # self.reader no longer points at it, so the worker cannot enter it again.
        # Wait for a read that was already in progress to return.
        deadline = time.monotonic() + 2.0
        while self.reading is reader and time.monotonic() < deadline:
            time.sleep(0.001)
        try:
            reader.resume()
        except Exception:
            pass

    def _checkStart(self) -> None:
        with self.lock:
            if self.thread is None and self.reader is not None and self.writer is not None:
                self.running = True
                self.thread = threading.Thread(target=self._run, name="k2aam-noise-blanker", daemon=True)
                self.thread.start()

    def _run(self) -> None:
        idle = 0
        while True:
            with self.lock:
                if not self.running:
                    break
                reader = self.reader
                self.reading = reader
            if reader is None:
                break
            try:
                data = reader.read()
            except ValueError:
                data = b""
            except BrokenPipeError:
                data = None
            finally:
                self.reading = None
            if data is None:
                # woken without data: this reader was taken away, or its buffer is gone
                idle += 1
                if idle > 40:
                    break
                time.sleep(0.05 if self.reader is reader else 0)
                continue
            idle = 0
            if len(data) == 0:
                continue
            out = data
            if not self.failed:
                try:
                    out = self.core.process(np.frombuffer(data, dtype=np.complex64)).tobytes()
                except Exception:
                    # never take the audio down with us: pass the signal through instead
                    self.failed = True
                    logger.exception("noise blanker failed; passing the signal through untouched")
            writer = self.writer
            if writer is None:
                continue
            try:
                writer.write(bytes(out))
            except BrokenPipeError:
                break
            except Exception:
                logger.exception("noise blanker could not write")
                break
