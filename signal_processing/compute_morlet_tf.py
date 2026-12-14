import numpy as np



def compute_morlet_tf(signal, srate, freqs, n_cycles=None, L2normalize=False):
    """Compute time-frequency power via Morlet wavelet convolution (FFT-based).

    For each frequency the signal is convolved with a complex Morlet wavelet
    whose bandwidth is set by n_cycles. The FFT of the signal is computed
    once and then multiplied by each wavelet's frequency-domain Gaussian,
    making this O(F * N log N) in total.

    Parameters
    ----------
    signal : 1-D ndarray, shape (n_samples,)
        EEG signal for one epoch (may include extension on either side).
    srate : float
        Sampling rate in Hz.
    freqs : 1-D ndarray
        Centre frequencies in Hz.
    n_cycles : float, array-like, or None
        Number of wavelet cycles per frequency.  When None (default) a
        variable scheme is used: n_cycles = max(3, freq / 2).  This gives
        better temporal resolution at low frequencies (individual slow
        waves are sharply localised) while preserving good frequency
        resolution at higher frequencies (spindles, beta, gamma).
        Pass a scalar to use the same value for every frequency.
    normalize : bool
        If True, L2-normalize each wavelet so it has unit energy. This
        makes power values comparable across frequencies. If False, the
        raw (unnormalized) power is returned.

    Returns
    -------
    power : 2-D float32 ndarray, shape (n_freqs, n_samples)
        Instantaneous power (squared magnitude of the analytic signal).
        Single precision: the result only feeds log-scaled display.
    """
    from scipy.fft import fft, ifft

    bank = _wavelet_bank(srate, len(signal), np.asarray(freqs), n_cycles, L2normalize)

    signal = signal - np.mean(signal)  # remove DC offset to avoid leakage into low-frequency wavelets
    signal_fft = fft(signal).astype(np.complex64)

    # One batched inverse FFT for all wavelets at once, instead of one per frequency.
    analytic = ifft(bank * signal_fft[None, :], axis=1, workers=-1)

    power = analytic.real ** 2
    power += analytic.imag ** 2  # in place: the squares of a full epoch are megabytes
    return power


# The frequency-domain wavelets depend only on (srate, window length, freqs, n_cycles,
# normalisation), never on the signal: building them is a (n_freqs x n_samples) exp,
# which costs more than the convolution it prepares. Every epoch of a recording shares
# one bank, so the last few are kept (a couple of windows' worth of memory).
_BANKS = {}
_BANK_ENTRIES = 4


def _wavelet_bank(srate, n_samples, freqs, n_cycles, L2normalize):
    """The (n_freqs, n_samples) complex64 frequency-domain Morlet wavelets."""
    key = (float(srate), n_samples, freqs.tobytes(), freqs.dtype.str,
           None if n_cycles is None else np.asarray(n_cycles, dtype=float).tobytes(),
           bool(L2normalize))
    bank = _BANKS.pop(key, None)
    if bank is None:
        if n_cycles is None:
            n_cycles_arr = np.maximum(3.0, freqs / 2.0)
        elif np.isscalar(n_cycles):
            n_cycles_arr = np.full(len(freqs), float(n_cycles))
        else:
            n_cycles_arr = np.asarray(n_cycles, dtype=float)

        fft_freqs = np.fft.fftfreq(n_samples, d=1.0 / srate).astype(np.float32)
        sigma_f = (freqs / n_cycles_arr).astype(np.float32)[:, None]
        spectra = np.exp(-0.5 * ((fft_freqs[None, :] - freqs.astype(np.float32)[:, None]) / sigma_f) ** 2)
        if L2normalize:
            spectra /= np.sqrt(np.sum(spectra ** 2, axis=1, keepdims=True))
        bank = spectra.astype(np.complex64)
        while len(_BANKS) >= _BANK_ENTRIES:
            del _BANKS[next(iter(_BANKS))]
    _BANKS[key] = bank  # re-inserted: least recently used is dropped first
    return bank
