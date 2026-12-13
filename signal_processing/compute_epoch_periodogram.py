import numpy as np
from .periodogram import periodogram_channel, periodogram_display
from .welch_psd import welch_psd
from .epoch_blocks import epoch_blocks

def all_epoch_periodograms(signal, starts, ends, srate):
    """Welch periodograms of every epoch of one channel's `signal`.

    `starts`/`ends` are the epochs' sample bounds (one entry per epoch). Returns
    (freqs, power) with power shaped (n_epochs, n_freqs), raw and untrimmed: the
    display-mode trim and scaling happen per epoch, in compute_epoch_periodogram.
    """
    starts = np.asarray(starts)
    lengths = np.asarray(ends) - starts

    # One nperseg for every epoch, so all epochs share one frequency axis (and one
    # output array) even when the first/last epoch is shorter than the rest.
    nperseg = min(int(lengths.min()), 2 * int(srate))

    # One batched Welch per distinct epoch length (a recording has one length, plus a
    # shorter first/last epoch when the epoch extension is clipped at the edges), instead
    # of one Welch call per epoch.
    power, freqs = None, None
    for length in np.unique(lengths):
        rows = np.flatnonzero(lengths == length)
        epochs = epoch_blocks(signal, starts[rows], 1, length, length)[:, 0]
        freqs, power_group = welch_psd(epochs, srate, nperseg)
        if power is None:
            power = np.empty((len(starts), power_group.shape[-1]), dtype=power_group.dtype)
        power[rows] = power_group

    return freqs, power


def compute_epoch_periodogram(ui, epoch_idx):
    """Return the periodogram for a given epoch using cached power and display-mode trim/scale.

    Looks up precomputed power in ui.epoch_periodogram_power[epoch_idx] and applies
    display-mode trim and scaling transformations.
    """
    channel_names = [ch["Channel_name"] for ch in ui.config[1]]

    # Look up precomputed raw power from cache, then trim and scale it for display
    freqs, power = periodogram_display(
        ui.epoch_periodogram_power[epoch_idx],
        ui.epoch_periodogram_freqs,
        ui.config[0]["Periodogram_limit_hz"][0],
        ui.config[0]["Periodogram_limit_hz"][1],
        ui.config[0].get("Periodogram_display_mode", "1/f Removed"),
    )

    return freqs, power, periodogram_channel(ui.config, channel_names)
