"""Pure part of the time-frequency panel: the settings it is drawn from, and the
turn of Morlet power into the image, frequencies and colour levels to draw. No Qt:
the panel (widgets.tfWidget) keeps the wavelet compute, its cache and the drawing.
"""

from typing import NamedTuple

import numpy as np

# Colour levels per display mode, used when the configuration holds none.
DEFAULT_LEVELS = {
    "Raw Power": (-1, 3),
    "L2-Normalized Power": (-1, 3),
    "Z-Standardized Power": (-3, 3),
    "dB (median baseline)": (0, 20),
}


class TfSettings(NamedTuple):
    """Everything the time-frequency panel is drawn from, read once from the general
    configuration. Defaults match config.default_config."""

    srate: float = 256.0
    epoch_length: float = 30
    display_mode: str = "dB (median baseline)"
    freq_scale: str = "Linear"
    freq_limits: tuple = (0.25, 45)
    time_unit: str = "Seconds"
    recording_start_time: str = "00:00"
    channel_label: str = ""
    channel_index: int = 0
    power_levels: tuple = ()  # colour levels of display_mode, empty = use DEFAULT_LEVELS
    show_ridge: bool = False
    colormap: str = ""

    @staticmethod
    def from_config(config, channel_index=0, colormap=""):
        """Build the settings from the general configuration dict (ui.config[0]).
        channel_index is the displayed channel's row (the caller resolves the label)."""
        display_mode = config.get("Wavelet_display_mode", "dB (median baseline)")
        freq_limits = config.get("Wavelet_frequency_limits_hz", [0.25, 45])
        power_limits = config.get("Wavelet_power_limits") or {}
        return TfSettings(
            srate=config["Sampling_rate_hz"],
            epoch_length=config["Epoch_length_s"],
            display_mode=display_mode,
            freq_scale=config.get("Wavelet_frequency_scale", "Linear"),
            freq_limits=tuple(freq_limits) if freq_limits else (),
            time_unit=config.get("EEG_panel_time_unit", "Seconds"),
            recording_start_time=config.get("Recording_start_time", "00:00"),
            channel_label=config.get("Wavelet_channel", ""),
            channel_index=channel_index,
            power_levels=tuple(power_limits.get(display_mode, ())),
            show_ridge=config.get("Wavelet_show_ridge", False),
            colormap=colormap,
        )


class TfNormStats(NamedTuple):
    """Night-wide per-frequency power statistics of the wavelet channel, on the
    wavelet frequency grid (see eeg.displayed_signal._compute_wavelet_normalisation)."""

    median: np.ndarray  # median of log10 power
    iqr: np.ndarray  # inter-quartile range of log10 power
    rms: np.ndarray  # root mean square of log10 power
    median_linear: np.ndarray  # median of linear power (dB baseline)

    def on_grid(self, freqs, grid):
        """The same statistics interpolated from `freqs` onto `grid`."""
        return TfNormStats(*(np.interp(grid, freqs, stat) for stat in self))


def display_freqs(freqs, freq_scale):
    """The frequencies the panel computes and displays on: the wavelet's own
    geometric grid (`freqs`), or a linear grid covering the same range."""
    if freq_scale == "Logarithmic":
        return freqs
    return np.linspace(freqs[0], freqs[-1], len(freqs))


def log_power(power):
    """log10 of Morlet power, floored so silence stays finite. The panel caches this
    (not the linear power): every display mode is built from it. One allocation: a full
    epoch is megabytes, and the floor's copy is written over by the logarithm."""
    out = np.maximum(power, 1e-30)
    return np.log10(out, out=out)


def tf_image(log_power, freqs, settings, norm_stats):
    """Turn `log_power` (n_freqs, n_times, log10 power on display_freqs(freqs, scale),
    see `log_power`) into what the panel draws: the image in display orientation
    (n_times, n_freqs), the displayed frequencies, and the colour levels.

    `freqs` is the wavelet grid the normalisation statistics are given on; when the
    displayed scale is linear they are interpolated onto the linear grid.
    """
    grid = display_freqs(freqs, settings.freq_scale)
    if settings.freq_scale != "Logarithmic":
        norm_stats = norm_stats.on_grid(freqs, grid)

    if settings.freq_limits:
        # The grid rises, so the displayed frequencies are a slice: a view, and the
        # per-frequency arithmetic below runs on the displayed rows only.
        freq_min, freq_max = settings.freq_limits
        rows = slice(int(np.searchsorted(grid, freq_min, "left")),
                     int(np.searchsorted(grid, freq_max, "right")))
        grid = grid[rows]
        log_power = log_power[rows]
        norm_stats = TfNormStats(*(stat[rows] for stat in norm_stats))

    mode = settings.display_mode
    if mode == "L2-Normalized Power":
        image = log_power / _column(norm_stats.rms)
    elif mode == "Z-Standardized Power":
        # robust z-score using night-wide log-power median/IQR per frequency
        image = (log_power - _column(norm_stats.median)) / _column(norm_stats.iqr)
    elif mode == "dB (median baseline)":
        # 10 * log10(power / baseline) = 10 * (log10(power) - log10(baseline))
        baseline_log = np.log10(np.maximum(norm_stats.median_linear, 1e-30))
        image = log_power - _column(baseline_log)
        image *= 10
    else:  # "Raw Power" and anything unknown: log10 power as-is
        image = log_power

    levels = list(settings.power_levels or DEFAULT_LEVELS.get(mode, (-1, 3)))

    # col-major drawing: first axis = x = time
    return image.T, grid, levels


def _column(stat):
    """A per-frequency statistic as a float32 column, so the image arithmetic stays
    single precision instead of being promoted to the statistics' double."""
    return np.asarray(stat, dtype=np.float32)[:, np.newaxis]
