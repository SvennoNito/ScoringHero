import numpy as np
from scipy.signal import welch


def compute_spectogram(eeg_data, times, srate, channel, epolen, winlen=4):
    """Welch power spectrum per epoch, averaged over sliding windows within the epoch.
    All windows of all epochs are gathered into one array and a single batched Welch
    call runs over the window axis (same window, segment length, detrend and scaling
    as before), then averaged per epoch; same output as a per-window, per-epoch loop."""
    nperseg = winlen * srate
    indices_window = [
        np.arange(start, start + nperseg)
        for start in range(0, epolen * srate + 2 * srate, 2 * srate)
    ]
    window_positions = np.stack(indices_window)  # (n_windows, nperseg)
    required_len = window_positions[-1, -1] + 1

    channel_data = eeg_data[channel]
    epoch_indices = np.stack([t[1][:required_len] for t in times])  # (n_epochs, required_len)
    epoch_signal = channel_data[epoch_indices]  # (n_epochs, required_len)
    segments = epoch_signal[:, window_positions]  # (n_epochs, n_windows, nperseg)

    freqs, psd = welch(
        segments,
        fs=srate,
        window="hann",
        nperseg=nperseg,
        detrend="constant",
        return_onesided=True,
        scaling="density",
        average="mean",
        axis=-1,
    )
    power = psd.mean(axis=1)

    return power, freqs
