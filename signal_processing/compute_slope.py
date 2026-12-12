import numpy as np

from .flatten_spectrum import flatten_spectrum


def compute_slope(power, freqs):
    """Aperiodic slope (FLAT's 2-24 Hz baseline slope) of every epoch of the
    spectrogram `power` (epochs x freqs). NaN where an epoch has no usable spectrum."""
    if power.size == 0 or freqs.size < 2:
        return np.full(power.shape[0], np.nan)
    return flatten_spectrum(power, freqs)[2]
