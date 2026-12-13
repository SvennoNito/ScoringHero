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

    freqs = np.asarray(freqs)

    if n_cycles is None:
        n_cycles_arr = np.maximum(3.0, freqs / 2.0)
    elif np.isscalar(n_cycles):
        n_cycles_arr = np.full(len(freqs), float(n_cycles))
    else:
        n_cycles_arr = np.asarray(n_cycles, dtype=float)

    n_samples = len(signal)
    signal = signal - np.mean(signal)  # remove DC offset to avoid leakage into low-frequency wavelets
    signal_fft = fft(signal).astype(np.complex64)
    fft_freqs = np.fft.fftfreq(n_samples, d=1.0 / srate).astype(np.float32)

    # All wavelets at once: (n_freqs, n_samples) Gaussians in the frequency domain,
    # then a single batched inverse FFT (threaded) instead of one per frequency.
    sigma_f = (freqs / n_cycles_arr).astype(np.float32)[:, None]
    spectra = np.exp(-0.5 * ((fft_freqs[None, :] - freqs.astype(np.float32)[:, None]) / sigma_f) ** 2)
    if L2normalize:
        spectra /= np.sqrt(np.sum(spectra ** 2, axis=1, keepdims=True))
    analytic = ifft(spectra.astype(np.complex64) * signal_fft[None, :], axis=1, workers=-1)

    return analytic.real ** 2 + analytic.imag ** 2
