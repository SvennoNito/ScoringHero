import numpy as np

from .welch_psd import welch_psd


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
    starts = getattr(times, "starts", None)
    if starts is None:  # a plain list of (times, indices, border) tuples
        starts = np.array([t[1][0] for t in times])
    # one gather straight into (n_epochs, n_windows, nperseg)
    segments = channel_data[starts[:, None, None] + window_positions]

    freqs, psd = welch_psd(segments, srate, nperseg, noverlap=0)
    power = psd.mean(axis=1)

    return power, freqs
