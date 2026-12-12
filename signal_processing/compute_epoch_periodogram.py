from scipy.ndimage import uniform_filter1d
import numpy as np
from .trim_power import trim_power
from .min_max_scale import min_max_scale
from .welch_psd import welch_psd
from .epoch_blocks import epoch_blocks
from utilities.overlay_state import get_active_analysis_data


def precompute_all_epoch_periodograms(ui):
    """Precompute Welch periodograms for all epochs on the configured periodogram channel.

    Stores raw (untrimmed) power and frequencies in ui.epoch_periodogram_power and
    ui.epoch_periodogram_freqs for fast lookup during navigation.

    Called by the displayed signal module when the epoch periodograms must be recomputed.
    """
    channel_names = [ch["Channel_name"] for ch in ui.config[1]]
    periodogram_channel_name = ui.config[0].get(
        "Periodogram_channel", channel_names[0] if channel_names else ""
    )
    channel_idx = ui.channel_name_to_idx.get(periodogram_channel_name, 0)

    signal = get_active_analysis_data(ui)[channel_idx, :]
    srate = int(ui.config[0]["Sampling_rate_hz"])

    starts = np.asarray(ui.times.starts[:ui.numepo])
    lengths = np.asarray(ui.times.ends[:ui.numepo]) - starts

    # One nperseg for every epoch, so all epochs share one frequency axis (and one
    # output array) even when the first/last epoch is shorter than the rest.
    nperseg = min(int(lengths.min()), 2 * srate)

    # One batched Welch per distinct epoch length (a recording has one length, plus a
    # shorter first/last epoch when the epoch extension is clipped at the edges), instead
    # of one Welch call per epoch.
    power, freqs = None, None
    for length in np.unique(lengths):
        rows = np.flatnonzero(lengths == length)
        epochs = epoch_blocks(signal, starts[rows], 1, length, length)[:, 0]
        freqs, power_group = welch_psd(epochs, srate, nperseg)
        if power is None:
            power = np.empty((ui.numepo, power_group.shape[-1]), dtype=power_group.dtype)
        power[rows] = power_group

    ui.epoch_periodogram_freqs = freqs  # (n_freqs,)
    ui.epoch_periodogram_power = power  # (n_epochs, n_freqs)


def compute_epoch_periodogram(ui, epoch_idx):
    """Return the periodogram for a given epoch using cached power and display-mode trim/scale.

    Looks up precomputed power in ui.epoch_periodogram_power[epoch_idx] and applies
    display-mode trim and scaling transformations.
    """
    channel_names = [ch["Channel_name"] for ch in ui.config[1]]
    periodogram_channel_name = ui.config[0].get(
        "Periodogram_channel", channel_names[0] if channel_names else ""
    )

    # Look up precomputed raw power from cache
    freqs = ui.epoch_periodogram_freqs
    power = ui.epoch_periodogram_power[epoch_idx].copy()

    # Apply trim to configured frequency limits
    power, freqs = trim_power(
        power,
        freqs,
        ui.config[0]["Periodogram_limit_hz"][0],
        ui.config[0]["Periodogram_limit_hz"][1],
    )

    # Apply display-mode scaling/transform
    display_mode = ui.config[0].get("Periodogram_display_mode", "1/f Removed")
    if display_mode == "1/f Removed":
        power_smooth = uniform_filter1d(power, size=20)
        power = power / power_smooth
        power = min_max_scale(power)
    elif display_mode == "dB":
        power = 10 * np.log10(np.maximum(power, 1e-30))
        power = min_max_scale(power)
    else:  # Raw Power
        power = min_max_scale(power)

    return freqs, power, periodogram_channel_name
