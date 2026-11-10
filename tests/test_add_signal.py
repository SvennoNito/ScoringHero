"""Add signal... menu wiring and end-to-end append-onto-an-open-recording flow.

The channel-append/resample scenarios build a minimal already-open recording by hand
(unloaded_ui with a handful of attributes set directly) rather than booting the full
load_wrapper -> _show_loaded pipeline: that pipeline's display/analysis step needs a
realistically long recording to avoid unrelated errors (same reasoning as
test_physio_event_import.py), which is out of scope here. eeg.load_wrapper.settings_changed
is stubbed out for these so the test only exercises add_signal_wrapper_busy/_show_added's
own state changes. The Event-only scenario instead uses the real, fully booted loaded_ui
recording: it never touches eeg_data/channels, so the real settings_changed pipeline runs
its cheap no-op fast path and needs no stub.
"""

import gzip
import json

import numpy as np
import pytest

import eeg.load_wrapper as load_wrapper_module
import eeg.physio_event_assignment_dialog as physio_dialog_module
import eeg.physio_signal_or_event_dialog as signal_or_event_dialog_module
from config.channel_settings import default_channels
from eeg.load_wrapper import _resolve_physio_filenames, add_signal_wrapper_busy
from scoring_model.events import Events


def _write_physio(directory, name, columns, rate_key, rate, rows):
    sidecar = {rate_key: rate, "Columns": columns}
    with open(directory / f"{name}.json", "w", encoding="utf-8") as f:
        json.dump(sidecar, f)
    with gzip.open(directory / f"{name}.tsv.gz", "wt") as f:
        for row in rows:
            f.write("\t".join(str(v) for v in row) + "\n")
    return str(directory / f"{name}.tsv.gz")


def _write_physio_event(directory, name, categorical_column, rows):
    sidecar = {"Columns": ["onset", categorical_column]}
    with open(directory / f"{name}.json", "w", encoding="utf-8") as f:
        json.dump(sidecar, f)
    with gzip.open(directory / f"{name}.tsv.gz", "wt") as f:
        for row in rows:
            f.write("\t".join(str(v) for v in row) + "\n")
    return str(directory / f"{name}.tsv.gz")


def test_add_signal_prompts_for_a_sidecar_less_file_the_same_way_load_signal_does(tmp_path, unloaded_ui, monkeypatch):
    """_resolve_physio_filenames is the shared helper add_signal_wrapper_busy and
    Load signal's _resolve_physio_ambiguities both call: a sidecar-less file in an Add
    batch gets the same Signal-or-Event prompt (see test_physio_no_sidecar_import.py
    for the full dialog-flow coverage; this only confirms Add reuses it)."""
    path = tmp_path / "bvp.tsv.gz"
    with gzip.open(path, "wt") as f:
        f.write("0.0\t1.0\n0.25\t2.0\n")

    def choose_event(self):
        self._choice = "event"
        return True

    monkeypatch.setattr(signal_or_event_dialog_module.PhysioSignalOrEventDialog, "exec", choose_event)
    resolutions = _resolve_physio_filenames([str(path)])
    assert resolutions == {str(path): ("event",)}


def _open_small_recording(ui, tmp_path):
    """Set the handful of attributes add_signal_wrapper_busy/_show_added read and
    mutate, as if a 1-channel, 4-sample-at-4-Hz recording were already open."""
    ui.filename = str(tmp_path / "recording")
    ui.eeg_data = np.array([[1.0, 2.0, 3.0, 4.0]])
    ui.config = [
        {"Sampling_rate_hz": 4, "Epoch_length_s": 30, "Extension_epoch_s": [0, 0]},
        default_channels(1, ["C3"]),
    ]
    ui.signal_names = ["C3"]
    ui.events = Events(30, 1)
    ui.eeg_data_ref = np.zeros((1, 4))
    ui.show_overlay = True
    ui.FilterWindow = "stale"


def test_add_signal_appends_a_new_channel_without_replacing_the_recording(tmp_path, unloaded_ui, monkeypatch, wait_loaded):
    ui = unloaded_ui
    _open_small_recording(ui, tmp_path)
    original_filename = ui.filename
    rebuilds = []
    monkeypatch.setattr(load_wrapper_module, "settings_changed", lambda ui, callback=None: rebuilds.append(ui))

    path = _write_physio(tmp_path, "acc", ["unix_timestamp", "acc"], "fs", 4,
                          [[0.0, 10.0], [0.25, 20.0], [0.5, 30.0], [0.75, 40.0]])
    errors = []
    add_signal_wrapper_busy(ui, [path], errors.append)
    wait_loaded(ui)

    assert errors == []
    assert ui.filename == original_filename  # the open recording keeps its own identity
    assert ui.config[0]["Sampling_rate_hz"] == 4
    assert [c["Channel_name"] for c in ui.config[1]] == ["C3", "acc"]
    assert ui.config[1][-1]["Signal_index"] == 1
    assert ui.signal_names == ["C3", "acc"]
    assert ui.eeg_data.shape == (2, 4)
    np.testing.assert_allclose(ui.eeg_data[0], [1.0, 2.0, 3.0, 4.0])
    np.testing.assert_allclose(ui.eeg_data[1], [10.0, 20.0, 30.0, 40.0])
    assert rebuilds == [ui]  # the displayed signal was told to rebuild
    assert ui.eeg_data_ref is None and ui.show_overlay is False  # overlay invalidated
    assert ui.FilterWindow is None  # cached filter window invalidated


def test_add_signal_resamples_the_open_recording_up_when_incoming_native_rate_is_higher(tmp_path, unloaded_ui, monkeypatch, wait_loaded):
    ui = unloaded_ui
    _open_small_recording(ui, tmp_path)
    monkeypatch.setattr(load_wrapper_module, "settings_changed", lambda ui, callback=None: None)

    rows = [[i * 0.125, (i + 1) * 10.0] for i in range(8)]  # 8 Hz, 1 s
    path = _write_physio(tmp_path, "fast", ["unix_timestamp", "fast"], "fs", 8, rows)
    errors = []
    add_signal_wrapper_busy(ui, [path], errors.append)
    wait_loaded(ui)

    assert errors == []
    assert ui.config[0]["Sampling_rate_hz"] == 8
    assert ui.eeg_data.shape == (2, 8)  # existing channel resampled 4 Hz -> 8 Hz too
    np.testing.assert_allclose(ui.eeg_data[1], [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0])


def test_add_signal_raises_a_clear_error_on_resulting_length_mismatch(tmp_path, unloaded_ui, monkeypatch, wait_loaded):
    ui = unloaded_ui
    _open_small_recording(ui, tmp_path)
    monkeypatch.setattr(load_wrapper_module, "settings_changed", lambda ui, callback=None: None)

    path = _write_physio(tmp_path, "acc", ["unix_timestamp", "acc"], "fs", 4,
                          [[0.0, 10.0], [0.25, 20.0], [0.5, 30.0]])  # only 3 samples
    errors = []
    add_signal_wrapper_busy(ui, [path], errors.append)
    wait_loaded(ui)

    assert len(errors) == 1
    assert "not yet supported" in str(errors[0])
    assert ui.eeg_data.shape == (1, 4)  # untouched


def test_add_signal_event_only_batch_adds_events_without_changing_channels(tmp_path, loaded_ui, wait_loaded, monkeypatch):
    ui = loaded_ui
    n_channels_before = len(ui.config[1])
    eeg_data_before = ui.eeg_data
    srate_before = ui.config[0]["Sampling_rate_hz"]
    spans_before_0 = ui.events.spans(0)
    spans_before_1 = ui.events.spans(1)

    path = _write_physio_event(tmp_path, "markers", "trial_type", [[0.0, "loud"], [1.0, "soft"]])
    monkeypatch.setattr(physio_dialog_module.PhysioEventAssignmentDialog, "exec", lambda self: True)

    errors = []
    add_signal_wrapper_busy(ui, [path], errors.append)
    wait_loaded(ui)

    assert errors == []
    assert len(ui.config[1]) == n_channels_before  # no new channels
    assert ui.eeg_data is eeg_data_before  # untouched
    assert ui.config[0]["Sampling_rate_hz"] == srate_before
    assert ui.events.label(0) == "loud"
    assert len(ui.events.spans(0)) == len(spans_before_0) + 1
    assert [0.0, 0.1] in ui.events.spans(0)
    assert ui.events.label(1) == "soft"
    assert len(ui.events.spans(1)) == len(spans_before_1) + 1
    assert [1.0, 1.1] in ui.events.spans(1)
