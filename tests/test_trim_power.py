import numpy as np

from signal_processing.periodogram import periodogram_display
from signal_processing.trim_power import trim_power


def test_normal_range_trims_as_before():
    freqs = np.array([0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10], dtype=float)
    power = freqs * 10
    trimmed_power, trimmed_freqs = trim_power(power, freqs, 4, 8)
    assert list(trimmed_freqs) == [4, 5, 6, 7, 8]
    assert list(trimmed_power) == [40, 50, 60, 70, 80]


def test_upper_limit_above_nyquist_clamps_to_available_range():
    """A 20 Hz Nyquist against the default 4-45 Hz limits keeps 4-20 Hz, not nothing."""
    freqs = np.arange(0, 20.5, 0.5)
    power = freqs * 10
    trimmed_power, trimmed_freqs = trim_power(power, freqs, 4, 45)
    assert trimmed_freqs[0] == 4
    assert trimmed_freqs[-1] == 20
    assert list(trimmed_power) == list(trimmed_freqs * 10)


def test_band_between_two_bins_keeps_the_nearest_bin():
    """A coarse frequency axis can have no bin inside the band; return the closest one
    rather than falling back to the whole spectrum."""
    freqs = np.array([0.0, 5.0, 10.0])
    power = np.array([1.0, 2.0, 3.0])
    trimmed_power, trimmed_freqs = trim_power(power, freqs, 1, 3)
    assert list(trimmed_freqs) == [0.0]
    assert list(trimmed_power) == [1.0]


def test_limits_entirely_above_nyquist_falls_back_to_full_range():
    """A 1 Hz signal's welch output tops out near 0.5 Hz; the default 4-45 Hz
    periodogram limits would otherwise select nothing and crash downstream
    (min_max_scale on an empty array)."""
    freqs = np.array([0.0, 0.1, 0.2, 0.3, 0.4, 0.5])
    power = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
    trimmed_power, trimmed_freqs = trim_power(power, freqs, 4, 45)
    assert list(trimmed_freqs) == list(freqs)
    assert list(trimmed_power) == list(power)


def _spectrum():
    freqs = np.arange(0.0, 50.0, 0.25)
    power = 1.0 / (freqs + 1.0)  # a 1/f-like spectrum
    return freqs, power


def test_display_raw_power_is_min_max_scaled_trimmed_power():
    freqs, power = _spectrum()
    out_freqs, out_power = periodogram_display(power, freqs, 4, 45, "Raw Power")
    assert out_freqs[0] == 4 and out_freqs[-1] <= 45
    assert out_power.min() == 0 and out_power.max() == 1
    # Raw power keeps the 1/f shape: monotonically decreasing
    assert np.all(np.diff(out_power) < 0)


def test_display_db_is_logarithmic():
    freqs, power = _spectrum()
    _, out_power = periodogram_display(power, freqs, 4, 45, "dB")
    assert out_power.min() == 0 and out_power.max() == 1
    # log of a 1/f spectrum is far straighter than the raw spectrum
    straightness = np.abs(np.diff(out_power, 2)).max()
    _, raw = periodogram_display(power, freqs, 4, 45, "Raw Power")
    assert straightness < np.abs(np.diff(raw, 2)).max()


def test_display_one_over_f_removed_flattens_the_background():
    freqs, power = _spectrum()
    peaked = power.copy()
    peaked[(freqs >= 11) & (freqs <= 13)] *= 3  # a spindle-like bump
    _, out_power = periodogram_display(peaked, freqs, 4, 45, "1/f Removed")
    assert out_power.min() == 0 and out_power.max() == 1
    # The bump, not the low-frequency 1/f background, is now the maximum
    assert 11 <= out_freqs_of_max(freqs, out_power) <= 13


def out_freqs_of_max(freqs, scaled_power):
    trimmed = freqs[(freqs >= 4) & (freqs <= 45)]
    return trimmed[int(np.argmax(scaled_power))]


def test_display_does_not_modify_its_input():
    freqs, power = _spectrum()
    original = power.copy()
    periodogram_display(power, freqs, 4, 45, "1/f Removed")
    assert np.array_equal(power, original)
