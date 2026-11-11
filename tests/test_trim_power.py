import numpy as np

from signal_processing.trim_power import trim_power


def test_normal_range_trims_as_before():
    freqs = np.array([0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10], dtype=float)
    power = freqs * 10
    trimmed_power, trimmed_freqs = trim_power(power, freqs, 4, 8)
    assert list(trimmed_freqs) == [4, 5, 6, 7, 8]
    assert list(trimmed_power) == [40, 50, 60, 70, 80]


def test_limits_entirely_above_nyquist_falls_back_to_full_range():
    """A 1 Hz signal's welch output tops out near 0.5 Hz; the default 4-45 Hz
    periodogram limits would otherwise select nothing and crash downstream
    (min_max_scale on an empty array)."""
    freqs = np.array([0.0, 0.1, 0.2, 0.3, 0.4, 0.5])
    power = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
    trimmed_power, trimmed_freqs = trim_power(power, freqs, 4, 45)
    assert list(trimmed_freqs) == list(freqs)
    assert list(trimmed_power) == list(power)
