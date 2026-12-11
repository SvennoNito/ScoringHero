"""Batched Welch power spectral density.

Same result as scipy.signal.welch(..., window="hann", detrend="constant",
scaling="density", average="mean", return_onesided=True) over the last axis, but it
keeps the input's dtype (float32 in, float32 out) and runs the transform over every
segment of every row in one multi-threaded FFT. scipy's own welch spends most of its
time on per-call copies and bookkeeping rather than on the transform; on a night of
EEG that is the difference between ~1.5 s and ~0.2 s while opening a recording.
"""

import numpy as np
from scipy.fft import rfft, rfftfreq


def welch_psd(data, fs, nperseg, noverlap=None):
    """Welch PSD of `data` (..., n_samples) over its last axis.

    Returns (freqs, psd) with psd shaped (..., n_freqs): the mean over all Hann-windowed,
    mean-detrended segments of length `nperseg` stepping by `nperseg - noverlap`
    (half-overlap by default, as scipy does). Segments that do not fit completely are
    dropped, again as scipy does.
    """
    nperseg = int(nperseg)
    if noverlap is None:
        noverlap = nperseg // 2
    step = nperseg - noverlap
    n = data.shape[-1]
    if n < nperseg:
        raise ValueError(f"nperseg={nperseg} exceeds the segment length {n}")

    dtype = np.float32 if data.dtype == np.float32 else np.float64
    window = np.hanning(nperseg + 1)[:-1].astype(dtype)  # periodic Hann, as scipy uses

    rows = int(np.prod(data.shape[:-1])) if data.ndim > 1 else 1
    flat = data.reshape(rows, n)
    n_segments = (n - nperseg) // step + 1
    n_freqs = nperseg // 2 + 1
    out = np.empty((rows, n_freqs), dtype=dtype)
    scale = dtype(1.0 / (fs * (window.astype(np.float64) ** 2).sum()))
    two_sided = slice(1, None if nperseg % 2 else -1)

    # Work in row blocks of ~64 MB: the windowed segments and their spectrum are far
    # larger than the signal itself, and a block that stays in cache runs faster than
    # one pass over an array the size of the whole recording.
    block = max(1, int(64e6) // max(1, n_segments * nperseg * np.dtype(dtype).itemsize))
    for first in range(0, rows, block):
        chunk = flat[first:first + block]
        segments = np.lib.stride_tricks.sliding_window_view(chunk, nperseg, axis=-1)[:, ::step, :]
        segments = segments.astype(dtype, copy=True)
        segments -= segments.mean(axis=-1, keepdims=True)  # detrend="constant"
        segments *= window

        spectrum = rfft(segments, axis=-1, workers=-1)
        power = spectrum.real ** 2  # cheaper than abs()**2: no square root per bin
        power += spectrum.imag ** 2
        power[..., two_sided] *= 2
        out[first:first + block] = power.mean(axis=-2)
    out *= scale

    shape = data.shape[:-1] if data.ndim > 1 else ()
    return rfftfreq(nperseg, 1 / fs), out.reshape(*shape, n_freqs)
