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
import eeg.physio_length_mismatch_dialog as length_mismatch_dialog_module
import eeg.physio_signal_or_event_dialog as signal_or_event_dialog_module
from config.channel_settings import default_channels
from eeg.load_wrapper import _resolve_physio_filenames, add_signal_wrapper_busy
from scoring_model.events import Events
from scoring_model.scoring import Scoring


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


def test_add_signal_shorter_batch_is_zero_padded_without_prompting(tmp_path, unloaded_ui, monkeypatch, wait_loaded):
    ui = unloaded_ui
    _open_small_recording(ui, tmp_path)
    monkeypatch.setattr(load_wrapper_module, "settings_changed", lambda ui, callback=None: None)

    path = _write_physio(tmp_path, "acc", ["unix_timestamp", "acc"], "fs", 4,
                          [[0.0, 10.0], [0.25, 20.0], [0.5, 30.0]])  # only 3 samples
    errors = []
    add_signal_wrapper_busy(ui, [path], errors.append)
    wait_loaded(ui)

    assert errors == []
    assert ui.eeg_data.shape == (2, 4)
    np.testing.assert_allclose(ui.eeg_data[1], [10.0, 20.0, 30.0, 0.0])  # zero-padded to fit


def _open_small_recording_with_epochs(ui, tmp_path):
    """Like _open_small_recording, but with a 1 s epoch length so the 4-sample-at-4-Hz
    recording is exactly 1 epoch (needed to exercise Scoring/Events growth on the
    truncate/extend length-mismatch dialog)."""
    ui.filename = str(tmp_path / "recording")
    ui.eeg_data = np.array([[1.0, 2.0, 3.0, 4.0]])
    ui.config = [
        {"Sampling_rate_hz": 4, "Epoch_length_s": 1, "Extension_epoch_s": [0, 0]},
        default_channels(1, ["C3"]),
    ]
    ui.signal_names = ["C3"]
    ui.numepo = 1
    ui.scoring = Scoring(1, 1)
    ui.scoring.set(0, "Wake", source="human")
    ui.events = Events(1, 1)
    ui.eeg_data_ref = np.zeros((1, 4))
    ui.show_overlay = True
    ui.FilterWindow = "stale"


def test_add_signal_longer_batch_shows_a_dialog_naming_both_lengths(tmp_path, unloaded_ui, monkeypatch, wait_loaded):
    ui = unloaded_ui
    _open_small_recording_with_epochs(ui, tmp_path)
    monkeypatch.setattr(load_wrapper_module, "settings_changed", lambda ui, callback=None: None)

    seen = []

    def fake_init(self, existing_epochs, new_epochs, parent=None):
        seen.append((existing_epochs, new_epochs))
        self._choice = "truncate"

    monkeypatch.setattr(length_mismatch_dialog_module.PhysioLengthMismatchDialog, "__init__", fake_init)
    monkeypatch.setattr(length_mismatch_dialog_module.PhysioLengthMismatchDialog, "exec", lambda self: True)

    rows = [[i * 0.25, (i + 1) * 10.0] for i in range(8)]  # 4 Hz, 2 s -> 2 epochs
    path = _write_physio(tmp_path, "acc", ["unix_timestamp", "acc"], "fs", 4, rows)
    errors = []
    add_signal_wrapper_busy(ui, [path], errors.append)
    wait_loaded(ui)

    assert errors == []
    assert seen == [(1, 2)]  # existing recording 1 epoch, incoming batch 2 epochs


def test_add_signal_truncate_cuts_the_batch_and_leaves_the_recording_unaffected(tmp_path, unloaded_ui, monkeypatch, wait_loaded):
    ui = unloaded_ui
    _open_small_recording_with_epochs(ui, tmp_path)
    monkeypatch.setattr(load_wrapper_module, "settings_changed", lambda ui, callback=None: None)
    scoring_before = ui.scoring
    events_before = ui.events

    def choose_truncate(self):
        self._choice = "truncate"
        return True

    monkeypatch.setattr(length_mismatch_dialog_module.PhysioLengthMismatchDialog, "exec", choose_truncate)

    rows = [[i * 0.25, (i + 1) * 10.0] for i in range(8)]  # 8 samples, longer than existing
    path = _write_physio(tmp_path, "acc", ["unix_timestamp", "acc"], "fs", 4, rows)
    errors = []
    add_signal_wrapper_busy(ui, [path], errors.append)
    wait_loaded(ui)

    assert errors == []
    assert ui.eeg_data.shape == (2, 4)  # recording's own length, batch cut to fit
    np.testing.assert_allclose(ui.eeg_data[0], [1.0, 2.0, 3.0, 4.0])
    np.testing.assert_allclose(ui.eeg_data[1], [10.0, 20.0, 30.0, 40.0])  # batch truncated
    assert ui.numepo == 1  # unaffected
    assert ui.scoring is scoring_before  # untouched: still the original object
    assert ui.scoring.stage(0) == "Wake"
    assert ui.events is events_before  # untouched


def test_add_signal_extend_grows_the_recording_with_unscored_epochs(tmp_path, unloaded_ui, monkeypatch, wait_loaded):
    ui = unloaded_ui
    _open_small_recording_with_epochs(ui, tmp_path)
    monkeypatch.setattr(load_wrapper_module, "settings_changed", lambda ui, callback=None: None)
    ui.scoring_comparison = Scoring(1, 1)  # a comparison belonging to the old, shorter length

    def choose_extend(self):
        self._choice = "extend"
        return True

    monkeypatch.setattr(length_mismatch_dialog_module.PhysioLengthMismatchDialog, "exec", choose_extend)

    rows = [[i * 0.25, (i + 1) * 10.0] for i in range(8)]  # 8 samples = 2 epochs
    path = _write_physio(tmp_path, "acc", ["unix_timestamp", "acc"], "fs", 4, rows)
    errors = []
    add_signal_wrapper_busy(ui, [path], errors.append)
    wait_loaded(ui)

    assert errors == []
    assert ui.eeg_data.shape == (2, 8)  # recording grown to the batch's length
    np.testing.assert_allclose(ui.eeg_data[0], [1.0, 2.0, 3.0, 4.0, 0.0, 0.0, 0.0, 0.0])  # zero-padded
    np.testing.assert_allclose(ui.eeg_data[1], [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0])
    assert ui.numepo == 2
    assert len(ui.scoring) == 2
    assert ui.scoring.stage(0) == "Wake"  # already-scored epoch kept exactly
    assert ui.scoring.stage(1) is None  # new epoch unscored
    assert ui.EpochCounter.spin.maximum() == 2
    assert ui.scoring_comparison is None  # the old-length comparison no longer lines up: dropped


def test_add_signal_cancelling_the_length_mismatch_dialog_aborts_the_whole_add(tmp_path, unloaded_ui, monkeypatch, wait_loaded):
    ui = unloaded_ui
    _open_small_recording_with_epochs(ui, tmp_path)
    monkeypatch.setattr(load_wrapper_module, "settings_changed", lambda ui, callback=None: None)
    eeg_data_before = ui.eeg_data
    scoring_before = ui.scoring
    n_channels_before = len(ui.config[1])

    monkeypatch.setattr(length_mismatch_dialog_module.PhysioLengthMismatchDialog, "exec", lambda self: False)

    rows = [[i * 0.25, (i + 1) * 10.0] for i in range(8)]
    path = _write_physio(tmp_path, "acc", ["unix_timestamp", "acc"], "fs", 4, rows)
    errors = []
    add_signal_wrapper_busy(ui, [path], errors.append)
    wait_loaded(ui)

    assert errors == []
    assert ui.eeg_data is eeg_data_before
    assert ui.scoring is scoring_before
    assert ui.numepo == 1
    assert len(ui.config[1]) == n_channels_before


def test_add_signal_event_only_batch_adds_events_without_changing_channels(tmp_path, loaded_ui, wait_loaded, monkeypatch):
    ui = loaded_ui
    n_channels_before = len(ui.config[1])
    eeg_data_before = ui.eeg_data
    srate_before = ui.config[0]["Sampling_rate_hz"]
    spans_before_1 = ui.events.spans(1)
    spans_before_2 = ui.events.spans(2)

    path = _write_physio_event(tmp_path, "markers", "trial_type", [[0.0, "loud"], [1.0, "soft"]])
    monkeypatch.setattr(physio_dialog_module.PhysioEventAssignmentDialog, "exec", lambda self: True)

    errors = []
    add_signal_wrapper_busy(ui, [path], errors.append)
    wait_loaded(ui)

    assert errors == []
    assert len(ui.config[1]) == n_channels_before  # no new channels
    assert ui.eeg_data is eeg_data_before  # untouched
    assert ui.config[0]["Sampling_rate_hz"] == srate_before
    # default mapping starts at slot 1/F1 (slot 0/A is never auto-assigned)
    assert ui.events.label(1) == "loud"
    assert len(ui.events.spans(1)) == len(spans_before_1) + 1
    assert [0.0, 0.1] in ui.events.spans(1)
    assert ui.events.label(2) == "soft"
    assert len(ui.events.spans(2)) == len(spans_before_2) + 1
    assert [1.0, 1.1] in ui.events.spans(2)


def test_add_signal_artefact_events_mark_their_epochs_unclean_and_are_saved(tmp_path, loaded_ui, wait_loaded, monkeypatch):
    """An Add goes through ui.edit_events: slot 0 (the artefact slot) marks the epochs
    it covers as unclean in the Scoring, and the scoring file is written."""
    ui = loaded_ui
    # the batch's onsets are anchored to its first timestamp, so this lands in epoch 0
    path = _write_physio_event(tmp_path, "artefacts", "trial_type", [[0.0, "bad"]])

    monkeypatch.setattr(physio_dialog_module.PhysioEventAssignmentDialog, "exec", lambda self: True)
    monkeypatch.setattr(physio_dialog_module.PhysioEventAssignmentDialog, "get_mapping",
                        lambda self: {"bad": (0, "Artefact")})
    saves = []
    monkeypatch.setattr(type(ui), "save_scoring", lambda self: saves.append(1))

    assert ui.scoring.clean(0)
    errors = []
    add_signal_wrapper_busy(ui, [path], errors.append)
    wait_loaded(ui)

    assert errors == []
    assert [0.0, 0.1] in ui.events.spans(0)
    assert not ui.scoring.clean(0)
    assert saves


def test_add_signal_malformed_sidecar_routes_to_on_error_instead_of_crashing(tmp_path, unloaded_ui):
    """Finding #1 regression: a present-but-unparseable sidecar makes
    classify_physio_file raise ValueError directly (no dialog involved), inside
    _resolve_physio_filenames, called before run_busy's try/except exists.
    add_signal_wrapper_busy must catch it and hand it to on_error."""
    ui = unloaded_ui
    tsv_path = _write_physio(tmp_path, "bvp", ["unix_timestamp", "bvp"], "fs", 4, [[0.0, 1.0]])
    (tmp_path / "bvp.json").write_text("{not valid json", encoding="utf-8")  # corrupt the sidecar

    errors = []
    add_signal_wrapper_busy(ui, [tsv_path], errors.append)

    assert len(errors) == 1
    assert isinstance(errors[0], ValueError)
    assert "sidecar" in str(errors[0]).lower()
