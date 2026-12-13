import numpy as np


def trim_power(power, freqs, lower_limit, upper_limit):
    """Power/freqs restricted to [lower_limit, upper_limit] over the last axis.

    The requested limits are first clamped to the frequency range the signal actually
    has, so a band that only partly exists (a 45 Hz upper limit against a signal whose
    Nyquist frequency is 20 Hz) yields the part that does exist instead of nothing. A
    band that falls between two frequency bins keeps the nearest bin. Only when the
    clamped band is genuinely empty -- the lower limit sits above the Nyquist frequency,
    e.g. a 1 Hz signal against the default 4-45 Hz limits -- does this fall back to the
    full available range, rather than returning an empty array that would crash the
    display downstream.
    """
    lower = max(lower_limit, freqs[0])
    upper = min(upper_limit, freqs[-1])
    if lower > upper:
        return power, freqs

    start = int(np.searchsorted(freqs, lower, side="left"))
    stop = int(np.searchsorted(freqs, upper, side="right"))
    if stop <= start:  # band narrower than one bin: keep the bin closest to it
        start = int(np.argmin(np.abs(freqs - (lower + upper) / 2)))
        stop = start + 1

    return power[..., start:stop], freqs[start:stop]
