import numpy as np

from .epoch_blocks import epoch_blocks
from .welch_psd import welch_psd


def compute_spectogram(eeg_data, times, srate, channel, epolen, winlen=4):
    """Welch power spectrum per epoch, averaged over sliding windows within the epoch.
    All windows of all epochs go into one array (a view of the signal where the epoch
    grid allows it, see epoch_blocks) and a single batched Welch call runs over the
    window axis, then averaged per epoch; same output as a per-window, per-epoch loop."""
    nperseg = winlen * srate
    window_step = 2 * srate
    n_windows = len(range(0, epolen * srate + window_step, window_step))

    channel_data = eeg_data[channel]
    starts = getattr(times, "starts", None)
    if starts is None:  # a plain list of (times, indices, border) tuples
        starts = np.array([t[1][0] for t in times])
    segments = epoch_blocks(channel_data, starts, n_windows, window_step, nperseg)

    freqs, psd = welch_psd(segments, srate, nperseg, noverlap=0)
    power = psd.mean(axis=1)

    return power, freqs
