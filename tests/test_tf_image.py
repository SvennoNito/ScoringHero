"""The pure time-frequency image: each display mode's transform, the colour levels
it is drawn with, and the frequency grid it is displayed on."""

import numpy as np
import pytest

from config.default_config import default_configuration
from signal_processing.tf_image import (DEFAULT_LEVELS, TfNormStats, TfSettings, display_freqs,
                                        log_power, tf_image)

FREQS = np.geomspace(1.0, 32.0, 8)


def _norm_stats():
    log_power = np.log10(np.linspace(1.0, 10.0, len(FREQS)))
    return TfNormStats(median=log_power, iqr=np.full(len(FREQS), 2.0),
                       rms=np.full(len(FREQS), 4.0),
                       median_linear=np.linspace(1.0, 10.0, len(FREQS)))


def _power():
    return np.linspace(1e-3, 10.0, len(FREQS) * 5).reshape(len(FREQS), 5)


def _settings(**kw):
    return TfSettings(freq_scale="Logarithmic", freq_limits=(), **kw)


def test_raw_power_is_log10_power_in_display_orientation():
    power = _power()
    image, freqs, levels = tf_image(log_power(power), FREQS,
                                    _settings(display_mode="Raw Power"), _norm_stats())
    assert image.shape == (5, len(FREQS))  # x = time, y = frequency
    assert np.allclose(image, np.log10(power).T)
    assert np.array_equal(freqs, FREQS)
    assert levels == list(DEFAULT_LEVELS["Raw Power"])


def test_l2_normalized_power_divides_log_power_by_the_rms_of_each_frequency():
    power, stats = _power(), _norm_stats()
    image, _, levels = tf_image(log_power(power), FREQS,
                                _settings(display_mode="L2-Normalized Power"), stats)
    assert np.allclose(image, (np.log10(power) / stats.rms[:, None]).T)
    assert levels == list(DEFAULT_LEVELS["L2-Normalized Power"])


def test_z_standardized_power_is_a_robust_z_score_of_log_power_per_frequency():
    power, stats = _power(), _norm_stats()
    image, _, levels = tf_image(log_power(power), FREQS,
                                _settings(display_mode="Z-Standardized Power"), stats)
    expected = (np.log10(power) - stats.median[:, None]) / stats.iqr[:, None]
    assert np.allclose(image, expected.T)
    assert levels == list(DEFAULT_LEVELS["Z-Standardized Power"])
    # power equal to the median baseline sits at zero
    at_median = np.repeat(10 ** stats.median[:, None], 5, axis=1)
    image, _, _ = tf_image(log_power(at_median), FREQS,
                           _settings(display_mode="Z-Standardized Power"), stats)
    assert np.allclose(image, 0.0, atol=1e-5)  # single precision: the image only feeds colours


def test_db_median_baseline_is_ten_log10_of_power_over_the_linear_median():
    power, stats = _power(), _norm_stats()
    image, _, levels = tf_image(log_power(power), FREQS,
                                _settings(display_mode="dB (median baseline)"), stats)
    assert np.allclose(image, (10 * np.log10(power / stats.median_linear[:, None])).T, atol=1e-5)
    assert levels == list(DEFAULT_LEVELS["dB (median baseline)"])
    # ten times the baseline is 10 dB above it
    tenfold = np.repeat(10 * stats.median_linear[:, None], 5, axis=1)
    image, _, _ = tf_image(log_power(tenfold), FREQS,
                           _settings(display_mode="dB (median baseline)"), stats)
    assert np.allclose(image, 10.0)


def test_zero_power_stays_finite_instead_of_minus_infinity():
    image, _, _ = tf_image(log_power(np.zeros((len(FREQS), 5))), FREQS,
                           _settings(display_mode="Raw Power"), _norm_stats())
    assert np.all(np.isfinite(image))


def test_configured_power_levels_win_over_the_display_modes_defaults():
    settings = _settings(display_mode="Raw Power", power_levels=(-2, 7))
    _, _, levels = tf_image(log_power(_power()), FREQS, settings, _norm_stats())
    assert levels == [-2, 7]


def test_frequency_limits_trim_both_the_image_and_the_frequencies():
    settings = TfSettings(display_mode="Raw Power", freq_scale="Logarithmic", freq_limits=(2, 16))
    image, freqs, _ = tf_image(log_power(_power()), FREQS, settings, _norm_stats())
    assert np.array_equal(freqs, FREQS[(FREQS >= 2) & (FREQS <= 16)])
    assert image.shape == (5, len(freqs))
    assert np.allclose(image, np.log10(_power())[(FREQS >= 2) & (FREQS <= 16), :].T)


def test_a_linear_scale_displays_a_linear_grid_with_the_stats_interpolated_onto_it():
    grid = display_freqs(FREQS, "Linear")
    assert np.allclose(grid, np.linspace(FREQS[0], FREQS[-1], len(FREQS)))
    stats = _norm_stats()
    power = _power()
    image, freqs, _ = tf_image(log_power(power), FREQS,
                               TfSettings(display_mode="Z-Standardized Power",
                                          freq_scale="Linear", freq_limits=()), stats)
    assert np.array_equal(freqs, grid)
    median = np.interp(grid, FREQS, stats.median)
    iqr = np.interp(grid, FREQS, stats.iqr)
    assert np.allclose(image, ((np.log10(power) - median[:, None]) / iqr[:, None]).T)


@pytest.mark.parametrize("mode", list(DEFAULT_LEVELS))
def test_every_display_mode_yields_a_finite_image_and_two_levels(mode):
    image, _, levels = tf_image(log_power(_power()), FREQS, _settings(display_mode=mode),
                                _norm_stats())
    assert np.all(np.isfinite(image)) and len(levels) == 2


def test_settings_from_config_match_the_default_configuration():
    config = default_configuration(2, 256, ["C3", "C4"])[0]
    settings = TfSettings.from_config(config, channel_index=1, colormap="viridis")
    assert settings.display_mode == config["Wavelet_display_mode"]
    assert settings.freq_scale == config["Wavelet_frequency_scale"]
    assert settings.freq_limits == tuple(config["Wavelet_frequency_limits_hz"])
    assert settings.power_levels == tuple(config["Wavelet_power_limits"][settings.display_mode])
    assert settings.channel_label == "C3" and settings.channel_index == 1
    assert settings.srate == config["Sampling_rate_hz"]
    assert settings.epoch_length == config["Epoch_length_s"]
    assert settings.colormap == "viridis"


def test_fallbacks_of_missing_keys_equal_the_default_configuration():
    """A setting absent from an older configuration file falls back to its default."""
    config = default_configuration(2, 256, ["C3", "C4"])[0]
    bare = {"Sampling_rate_hz": config["Sampling_rate_hz"], "Epoch_length_s": config["Epoch_length_s"]}
    settings = TfSettings.from_config(bare)
    assert settings.display_mode == config["Wavelet_display_mode"]
    assert settings.freq_scale == config["Wavelet_frequency_scale"]
    assert settings.freq_limits == tuple(config["Wavelet_frequency_limits_hz"])
    assert settings.time_unit == config["EEG_panel_time_unit"]
    assert settings.recording_start_time == config["Recording_start_time"]
    assert settings.show_ridge == config["Wavelet_show_ridge"]
