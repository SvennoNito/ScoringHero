import numpy as np

from .flatten_spectrum import flatten_spectrum

# The frequency range FLAT analyses; a spectrum must be positive and finite in it.
_ANALYSED = (0.3, 45)


def compute_slope(power, freqs):
    """Aperiodic slope (FLAT's 2-24 Hz baseline slope) of every epoch of the spectrogram
    `power` (epochs x freqs)."""
    return compute_slope_and_baseline(power, freqs)[0]


def compute_slope_and_baseline(power, freqs):
    """(slope, baseline) of every epoch of the spectrogram `power` (epochs x freqs):
    FLAT's 2-24 Hz baseline slope and the aperiodic baseline itself (same shape as
    `power`, NaN outside 0.3-45 Hz). NaN where an epoch has no usable spectrum: a flat
    or clipped epoch can hold zeros, which FLAT rejects, so such epochs are passed as
    NaN and get no slope instead of failing the whole recording."""
    power, freqs = np.asarray(power, dtype=float), np.asarray(freqs, dtype=float)
    if power.size == 0 or freqs.size < 2 or np.any(np.diff(freqs) <= 0):
        return np.full(power.shape[0], np.nan), np.full_like(power, np.nan)
    analysed = (freqs >= _ANALYSED[0]) & (freqs <= _ANALYSED[1])
    if analysed.sum() < 2:
        return np.full(power.shape[0], np.nan), np.full_like(power, np.nan)
    usable = np.all(np.isfinite(power[:, analysed]) & (power[:, analysed] > 0), axis=1)
    if not usable.all():
        power = np.where(usable[:, None], power, np.nan)
    _, baseline, slope = flatten_spectrum(power, freqs)
    return slope, baseline
