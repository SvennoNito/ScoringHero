"""Time-frequency per-epoch cache: revisiting an epoch reuses its computed result
without recomputing; the cache is cleared when a time-frequency setting, the
displayed channel's channel settings, or the recording itself changes."""

import numpy as np

import widgets.tfWidget as tf_widget_module
from config.apply_changes import apply_changes
from eeg.displayed_signal import settings_changed
from eeg.load_wrapper import load_wrapper
from utilities.tf_config_helper import call_tf_widget


def _count_calls(monkeypatch):
    """Wrap compute_morlet_tf to count real (uncached) computations, still delegating."""
    calls = []
    original = tf_widget_module.compute_morlet_tf

    def wrapper(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(tf_widget_module, "compute_morlet_tf", wrapper)
    return calls


def test_revisiting_an_epoch_reuses_the_cached_image_without_recomputing(loaded_ui, monkeypatch):
    ui = loaded_ui
    ui.navigation.goto(0)
    call_tf_widget(ui, ui.this_epoch, 0.0)  # settle epoch 0 under boot's fresh cache before counting

    def step(direction):
        """Navigate and paint now: navigation defers the TF panel to an idle timer."""
        ui.navigation.goto(ui.this_epoch + direction)
        ui.navigation.flush()

    calls = _count_calls(monkeypatch)
    step(1)  # epoch 1: first visit, computes
    assert len(calls) == 1
    image_epoch1 = ui.TFWidget.img.image.copy()

    step(1)  # epoch 2: first visit, computes
    assert len(calls) == 2

    step(-1)  # back to epoch 1: cached, no recompute
    assert len(calls) == 2
    assert np.array_equal(ui.TFWidget.img.image, image_epoch1)


def test_changing_a_time_frequency_setting_matches_a_fresh_compute(loaded_ui):
    ui = loaded_ui
    ui.navigation.goto(3)
    call_tf_widget(ui, ui.this_epoch, 0.0)  # seed the cache for epoch 3 under the current frequency scale

    other_scale = "Linear" if ui.config[0]["Wavelet_frequency_scale"] == "Logarithmic" else "Logarithmic"
    ui.config[0]["Wavelet_frequency_scale"] = other_scale
    apply_changes(["Wavelet_frequency_scale"], ui)  # clears the TF cache; redraws epoch 3
    image_after_change = ui.TFWidget.img.image.copy()

    # Force a genuinely fresh compute of the same epoch under the now-current settings.
    ui.tf_cache.clear()
    call_tf_widget(ui, ui.this_epoch, 0.0)
    assert np.array_equal(ui.TFWidget.img.image, image_after_change)


def test_changing_the_displayed_channels_own_settings_matches_a_fresh_compute(loaded_ui):
    ui = loaded_ui
    ui.navigation.goto(3)
    call_tf_widget(ui, ui.this_epoch, 0.0)  # seed the cache for epoch 3

    wavelet_channel = ui.config[0]["Wavelet_channel"]
    idx = next(i for i, c in enumerate(ui.config[1]) if c["Channel_name"] == wavelet_channel)
    ui.config[1][idx]["Filter_hp_enabled"] = True
    ui.config[1][idx]["Filter_hp_cutoff"] = 1.0
    settings_changed(ui)  # what the Channels page does on an edit; clears the TF cache
    image_after_change = ui.TFWidget.img.image.copy()

    ui.tf_cache.clear()
    call_tf_widget(ui, ui.this_epoch, 0.0)
    assert np.array_equal(ui.TFWidget.img.image, image_after_change)


def test_changing_an_unrelated_channels_settings_keeps_the_cache(loaded_ui, monkeypatch):
    ui = loaded_ui
    ui.navigation.goto(3)
    call_tf_widget(ui, ui.this_epoch, 0.0)

    wavelet_channel = ui.config[0]["Wavelet_channel"]
    other_idx = next(i for i, c in enumerate(ui.config[1]) if c["Channel_name"] != wavelet_channel)
    ui.config[1][other_idx]["Filter_hp_enabled"] = True
    ui.config[1][other_idx]["Filter_hp_cutoff"] = 1.0
    settings_changed(ui)

    calls = _count_calls(monkeypatch)
    call_tf_widget(ui, ui.this_epoch, 0.0)  # epoch 3 is still cached: the edited channel isn't the TF channel
    assert len(calls) == 0


def test_loading_another_recording_clears_the_cache(loaded_ui, wait_loaded, monkeypatch):
    ui = loaded_ui
    ui.navigation.goto(3)
    call_tf_widget(ui, ui.this_epoch, 0.0)  # cache epoch 3 before reloading

    load_wrapper(ui, "eeglab")
    wait_loaded(ui)

    calls = _count_calls(monkeypatch)
    ui.navigation.goto(3)
    call_tf_widget(ui, ui.this_epoch, 0.0)
    assert len(calls) == 1  # the new recording's cache holds nothing for epoch 3
