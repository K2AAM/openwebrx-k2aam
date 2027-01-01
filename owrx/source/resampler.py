from owrx.source import SdrSource
from pycsdr.modules import Buffer, FirDecimate, Shift
from pycsdr.types import Format
from csdr.chain import Chain


class Resampler(SdrSource):
    def onPropertyChange(self, changes):
        self.logger.warning("Resampler is unable to handle property changes: {0}".format(changes))

    def __init__(self, props, sdr, passband=None):
        """passband: width in Hz, around the center, that must stay clean.

        By default nearly the whole output is usable. A caller that needs only
        part of it can say so and get a much shorter, cheaper filter: aliases
        may then fall between the passband and the edge of the output.
        """
        sdrProps = sdr.getProps()
        shift = (sdrProps["center_freq"] - props["center_freq"]) / sdrProps["samp_rate"]
        decimation = int(float(sdrProps["samp_rate"]) / props["samp_rate"])
        if_samp_rate = sdrProps["samp_rate"] / decimation
        transition_bw = 0.15 * (if_samp_rate / float(sdrProps["samp_rate"]))
        if passband is not None:
            if not 0 < passband < if_samp_rate:
                raise ValueError("passband must be narrower than the resampled output")
            # half of the available gap: keeps images of the passband 60 dB down,
            # which is about what the filter window can do at any length
            relaxed = 0.5 * min(1 - passband / if_samp_rate, 0.8) / decimation
            transition_bw = max(transition_bw, relaxed)
        props["samp_rate"] = if_samp_rate

        self.chain = Chain([
            Shift(shift),
            FirDecimate(decimation, transition_bw)
        ])

        self.chain.setReader(sdr.getBuffer().getReader())

        super().__init__(None, props)

    def getBuffer(self):
        if self.buffer is None:
            self.buffer = Buffer(Format.COMPLEX_FLOAT)
            self.chain.setWriter(self.buffer)
        return self.buffer

    def stop(self):
        self.chain.stop()
        self.chain = None
        self.buffer = None
        super().stop()

    def activateProfile(self, profile_id=None):
        self.logger.warning("Resampler does not support setting profiles")
        pass

    def validateProfiles(self):
        # resampler does not support profiles
        pass
