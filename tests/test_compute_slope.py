"""Aperiodic slope per epoch (FLAT); see GLOSSARY: Aperiodic slope."""

import numpy as np

from signal_processing.compute_slope import compute_slope

FREQS = np.arange(0, 45.25, 0.25)


def _power_law(exponent, n_epochs=3):
    spectrum = np.where(FREQS > 0, np.maximum(FREQS, 0.25) ** -exponent, 1.0)
    return np.tile(spectrum, (n_epochs, 1))


def test_slope_of_a_power_law_is_minus_its_exponent():
    slopes = compute_slope(_power_law(1.5), FREQS)
    assert np.allclose(slopes, -1.5, atol=0.1)


def test_epoch_with_zero_power_gets_no_slope_instead_of_failing():
    power = _power_law(1.5)
    power[1, 40] = 0.0  # a flat or clipped epoch: Welch returns exact zeros
    slopes = compute_slope(power, FREQS)
    assert np.isnan(slopes[1])
    assert np.allclose(slopes[[0, 2]], -1.5, atol=0.1)


def test_epoch_with_non_finite_power_gets_no_slope():
    power = _power_law(1.5)
    power[0, 10] = np.nan
    power[2, 10] = np.inf
    slopes = compute_slope(power, FREQS)
    assert np.isnan(slopes[0]) and np.isnan(slopes[2]) and not np.isnan(slopes[1])
