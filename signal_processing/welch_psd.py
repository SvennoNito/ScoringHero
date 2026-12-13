"""Batched Welch power spectral density.

Same result as scipy.signal.welch(..., window="hann", detrend="constant",
scaling="density", average="mean", return_onesided=True) over the last axis, but it
keeps the input's dtype (float32 in, float32 out) and runs the transform over every
segment of every row in one multi-threaded FFT. scipy's own welch spends most of its
time on per-call copies and bookkeeping rather than on the transform; on a night of
EEG that is the difference between ~1.5 s and ~0.2 s while opening a recording.
"""

import numpy as np



def welch_psd(data, fs, nperseg, noverlap=None):
    """Welch PSD of `data` (..., n_samples) over its last axis.

    Returns (freqs, psd) with psd shaped (..., n_freqs): the mean over all Hann-windowed,
    mean-detrended segments of length `nperseg` stepping by `nperseg - noverlap`
    (half-overlap by default, as scipy does). Segments that do not fit completely are
    dropped, again as scipy does.
    """
    from scipy.fft import rfft, rfftfreq

    nperseg = int(nperseg)
    if noverlap is None:
        noverlap = nperseg // 2
    step = nperseg - noverlap
    n = data.shape[-1]
    if n < nperseg:
        raise ValueError(f"nperseg={nperseg} exceeds the segment length {n}")

    dtype = np.float32 if data.dtype == np.float32 else np.float64
    window = np.hanning(nperseg + 1)[:-1].astype(dtype)  # periodic Hann, as scipy uses

    work = data.reshape(1, n) if data.ndim == 1 else data
    n_segments = (n - nperseg) // step + 1
    n_freqs = nperseg // 2 + 1
    out = np.empty((*work.shape[:-1], n_freqs), dtype=dtype)
    scale = dtype(1.0 / (fs * (window.astype(np.float64) ** 2).sum()))
    two_sided = slice(1, None if nperseg % 2 else -1)

    # Work in blocks of ~64 MB: the windowed segments and their spectrum are far larger
    # than the signal itself, and a block that stays in cache runs faster than one pass
    # over an array the size of the whole recording. The input keeps its shape, so a
    # strided view of the signal (as the spectrogram hands in) is copied once, here,
    # instead of being flattened into a full-size array first. Blocking goes over the
    # first axis, and over the segments as well when a single row is already too big
    # (one long channel, as the epoch periodograms hand in).
    itemsize = np.dtype(dtype).itemsize
    budget = int(64e6)
    per_row = int(np.prod(work.shape[1:-1])) * n_segments * nperseg * itemsize
    block = max(1, budget // max(1, per_row))
    per_segment = max(1, int(np.prod(work.shape[1:-1]))) * block * nperseg * itemsize
    seg_block = max(1, budget // max(1, per_segment))
    for first in range(0, work.shape[0], block):
        chunk = work[first:first + block]
        windows = np.lib.stride_tricks.sliding_window_view(chunk, nperseg, axis=-1)[..., ::step, :]
        total = np.zeros((*chunk.shape[:-1], n_freqs), dtype=dtype)
        for seg_first in range(0, n_segments, seg_block):
            segments = windows[..., seg_first:seg_first + seg_block, :].astype(dtype, copy=True)
            segments -= segments.mean(axis=-1, keepdims=True)  # detrend="constant"
            segments *= window

            spectrum = rfft(segments, axis=-1, workers=-1)
            power = spectrum.real ** 2  # cheaper than abs()**2: no square root per bin
            power += spectrum.imag ** 2
            power[..., two_sided] *= 2
            total += power.sum(axis=-2)
        out[first:first + block] = total / n_segments
    out *= scale

    return rfftfreq(nperseg, 1 / fs), out.reshape(*data.shape[:-1], n_freqs)
