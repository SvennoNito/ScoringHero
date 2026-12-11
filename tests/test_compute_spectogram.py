"""Equivalence of the batched spectrogram against the old per-epoch, per-window Welch
loop (ticket #120): same shape, frequencies and values on the example recording and on
a synthetic very-low-rate signal mirroring the multi-day temperature physio example."""

import numpy as np
from scipy.signal import welch

from signal_processing.compute_spectogram import compute_spectogram
from signal_processing.times_vector import turn_into_epochs


def _old_compute_spectogram(eeg_data, times, srate, channel, epolen, winlen=4):
    """The original implementation (one Welch call per window per epoch), kept here
    only as a reference oracle; not used by production code."""
    indices_window = [
        np.arange(start, start + srate * winlen)
        for start in range(0, epolen * srate + 2 * srate, 2 * srate)
    ]
    n_windows = len(indices_window)
    n_freqs = int(winlen * srate / 2 + 1)
    power = np.zeros((len(times), n_freqs))
    for i_epoch, times_indices_epoch in enumerate(times):
        indices_epoch = times_indices_epoch[1]
        for i_window, index_window in enumerate(indices_window):
            indices = indices_epoch[index_window]
            freqs, psd = welch(
                eeg_data[channel][indices],
                fs=srate,
                window="hann",
                nperseg=winlen * srate,
                detrend="constant",
                return_onesided=True,
                scaling="density",
                average="mean",
            )
            power[i_epoch, :] += psd
    power /= n_windows
    return power, freqs


def test_vectorized_spectrogram_matches_old_loop_on_the_example_recording(loaded_ui):
    ui = loaded_ui
    srate = ui.config[0]["Sampling_rate_hz"]
    epolen = ui.config[0]["Epoch_length_s"]
    channel = 0

    power, freqs = compute_spectogram(ui.eeg_data, ui.times, srate, channel, epolen)
    old_power, old_freqs = _old_compute_spectogram(ui.eeg_data, ui.times, srate, channel, epolen)

    # eeg_data is float32 here; batching changes the order of floating-point
    # operations (still the same algorithm), so the tolerance is float32-scale rather
    # than assert_allclose's float64-scale default. The absolute floor covers the
    # high-frequency bins, ~14 orders below the peak, where float32 keeps no digits.
    np.testing.assert_allclose(freqs, old_freqs)
    assert power.shape == old_power.shape
    np.testing.assert_allclose(power, old_power, rtol=1e-5, atol=1e-9 * old_power.max())


def test_vectorized_spectrogram_matches_old_loop_on_a_synthetic_low_rate_signal():
    """Mirrors the ~1 Hz, multi-day temperature physio recording: one channel, epochs
    extended on both sides via turn_into_epochs, same as the real opening path."""
    srate = 1
    epolen = 30
    n_epochs = 25
    extend = 5
    n_samples = n_epochs * epolen * srate + 2 * extend * srate
    rng = np.random.default_rng(0)
    eeg_data = rng.normal(size=(1, n_samples))
    times = turn_into_epochs(n_samples, epolen, srate, extend, extend)

    power, freqs = compute_spectogram(eeg_data, times, srate, 0, epolen)
    old_power, old_freqs = _old_compute_spectogram(eeg_data, times, srate, 0, epolen)

    np.testing.assert_allclose(freqs, old_freqs)
    assert power.shape == old_power.shape
    np.testing.assert_allclose(power, old_power)
