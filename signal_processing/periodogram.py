"""Shared periodogram presentation: frequency trimming, display modes, channel choice.

Both periodogram paths (the painted-selection one and the cached per-epoch one) turn a
raw Welch power spectrum into what the panel draws, and both resolve the configured
periodogram channel the same way. That logic lives here so the two paths cannot drift.
"""

import numpy as np


from .min_max_scale import min_max_scale
from .trim_power import trim_power


def periodogram_display(power, freqs, lower_limit, upper_limit, display_mode):
    """Return (freqs, power) trimmed to [lower_limit, upper_limit] and scaled for display.

    Display modes: "1/f Removed" divides the spectrum by its own 20-bin running mean,
    "dB" takes 10*log10, anything else ("Raw Power") keeps the power as is. Every mode
    ends min-max scaled, since the panel's y axis is unitless. Pure: `power` is not
    modified in place.
    """
    from scipy.ndimage import uniform_filter1d

    power, freqs = trim_power(power, freqs, lower_limit, upper_limit)

    if display_mode == "1/f Removed":
        power = power / uniform_filter1d(power, size=20)
    elif display_mode == "dB":
        power = 10 * np.log10(np.maximum(power, 1e-30))

    return freqs, min_max_scale(power)


def periodogram_channel(config, channel_names):
    """Name of the channel the periodogram is computed on, per the configuration."""
    return config[0].get(
        "Periodogram_channel", channel_names[0] if channel_names else "Channel 1"
    )
