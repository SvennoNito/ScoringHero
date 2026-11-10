"""No-sidecar physio import wiring: a sidecar-less .tsv.gz prompts Signal-or-Event
before anything else, Signal feeds its dialog's rate+names straight into the
resolution eeg.load_physio.load_physio_batch_with_resolutions expects, and Event
resolves with no further prompt (its default-label fallback is exercised once the
result reaches #111's slot-assignment dialog, covered in test_physio_event_import.py
and test_load_physio.py's mixed-batch test).

These exercise eeg.load_wrapper._resolve_physio_ambiguities directly rather than the
full load_wrapper -> _show_loaded GUI pipeline: that pipeline's display/analysis step
needs a realistically long recording to avoid unrelated errors, which is out of scope
here (this orchestration layer's only job is turning dialog answers into a resolutions
dict)."""

import gzip
import json
from types import SimpleNamespace

import eeg.physio_signal_details_dialog as signal_details_dialog_module
import eeg.physio_signal_or_event_dialog as signal_or_event_dialog_module
from eeg.load_wrapper import _resolve_physio_ambiguities, load_wrapper_busy


def _write_no_sidecar(directory, name, rows):
    with gzip.open(directory / f"{name}.tsv.gz", "wt") as f:
        for row in rows:
            f.write("\t".join(str(v) for v in row) + "\n")
    return str(directory / f"{name}.tsv.gz")


def test_sidecar_present_file_is_never_prompted(tmp_path, unloaded_ui, monkeypatch):
    def fail_if_shown(self):
        raise AssertionError("should not prompt a file that already has a sidecar")

    monkeypatch.setattr(signal_or_event_dialog_module.PhysioSignalOrEventDialog, "exec", fail_if_shown)

    sidecar = {"fs": 4, "Columns": ["unix_timestamp", "bvp"]}
    (tmp_path / "bvp.json").write_text(json.dumps(sidecar), encoding="utf-8")
    path = _write_no_sidecar(tmp_path, "bvp", [[0.0, 1.0]])
    ui = SimpleNamespace(filename=path[: -len(".tsv.gz")])

    assert _resolve_physio_ambiguities(ui, "physio", None) == {}


def test_sidecar_less_file_prompts_signal_or_event_choice(tmp_path, unloaded_ui, monkeypatch):
    path = _write_no_sidecar(tmp_path, "bvp", [[0.0, 1.0], [0.25, 2.0]])
    ui = SimpleNamespace(filename=path[: -len(".tsv.gz")])

    prompted = []

    def fake_choice_exec(self):
        prompted.append(True)
        self._choose_event()
        return True

    monkeypatch.setattr(signal_or_event_dialog_module.PhysioSignalOrEventDialog, "exec", fake_choice_exec)

    resolutions = _resolve_physio_ambiguities(ui, "physio", None)

    assert prompted == [True]
    assert resolutions == {path: ("event",)}


def test_signal_choice_opens_rate_and_names_dialog_with_column_count_derived_defaults(
    tmp_path, unloaded_ui, monkeypatch
):
    path = _write_no_sidecar(tmp_path, "acc", [[0.0, 1.0, 2.0, 3.0]])  # 3 channels + timestamp
    ui = SimpleNamespace(filename=path[: -len(".tsv.gz")])

    monkeypatch.setattr(
        signal_or_event_dialog_module.PhysioSignalOrEventDialog, "exec",
        lambda self: (self._choose_signal(), True)[1],
    )

    seen_defaults = {}

    def fake_details_exec(self):
        seen_defaults["names"] = self.get_channel_names()
        self._rate_edit.setText("4.0")
        return True

    monkeypatch.setattr(signal_details_dialog_module.PhysioSignalDetailsDialog, "exec", fake_details_exec)

    resolutions = _resolve_physio_ambiguities(ui, "physio", None)

    assert seen_defaults["names"] == ["acc_1", "acc_2", "acc_3"]
    assert resolutions == {path: ("signal", 4.0, ["acc_1", "acc_2", "acc_3"])}


def test_cancelling_the_signal_or_event_choice_aborts_with_no_resolutions(tmp_path, unloaded_ui, monkeypatch):
    path = _write_no_sidecar(tmp_path, "bvp", [[0.0, 1.0]])
    ui = SimpleNamespace(filename=path[: -len(".tsv.gz")])

    monkeypatch.setattr(signal_or_event_dialog_module.PhysioSignalOrEventDialog, "exec", lambda self: False)

    assert _resolve_physio_ambiguities(ui, "physio", None) is None


def test_cancelling_the_signal_details_dialog_aborts_with_no_resolutions(tmp_path, unloaded_ui, monkeypatch):
    path = _write_no_sidecar(tmp_path, "bvp", [[0.0, 1.0]])
    ui = SimpleNamespace(filename=path[: -len(".tsv.gz")])

    monkeypatch.setattr(
        signal_or_event_dialog_module.PhysioSignalOrEventDialog, "exec",
        lambda self: (self._choose_signal(), True)[1],
    )
    monkeypatch.setattr(signal_details_dialog_module.PhysioSignalDetailsDialog, "exec", lambda self: False)

    assert _resolve_physio_ambiguities(ui, "physio", None) is None


def test_mixed_batch_prompts_only_the_sidecar_less_extra_file(tmp_path, unloaded_ui, monkeypatch):
    sidecar = {"fs": 4, "Columns": ["unix_timestamp", "bvp"]}
    (tmp_path / "bvp.json").write_text(json.dumps(sidecar), encoding="utf-8")
    primary = _write_no_sidecar(tmp_path, "bvp", [[0.0, 1.0]])
    extra = _write_no_sidecar(tmp_path, "markers", [[0.0, "loud"]])
    ui = SimpleNamespace(filename=primary[: -len(".tsv.gz")])

    monkeypatch.setattr(
        signal_or_event_dialog_module.PhysioSignalOrEventDialog, "exec",
        lambda self: (self._choose_event(), True)[1],
    )

    resolutions = _resolve_physio_ambiguities(ui, "physio", [extra])

    assert resolutions == {extra: ("event",)}


def test_invalid_sampling_rate_entered_in_the_rate_dialog_routes_to_on_error(tmp_path, unloaded_ui, monkeypatch):
    """Finding #1 regression: a bad rate entered in the no-sidecar rate+names dialog
    raises a ValueError inside _resolve_physio_filenames; load_wrapper_busy must catch
    it and hand it to on_error, not let it crash out of the GUI slot."""
    path = _write_no_sidecar(tmp_path, "bvp", [[0.0, 1.0]])
    ui = unloaded_ui
    ui.filename = path[: -len(".tsv.gz")]

    monkeypatch.setattr(
        signal_or_event_dialog_module.PhysioSignalOrEventDialog, "exec",
        lambda self: (self._choose_signal(), True)[1],
    )

    def fake_details_exec(self):
        self._rate_edit.setText("0")
        return True

    monkeypatch.setattr(signal_details_dialog_module.PhysioSignalDetailsDialog, "exec", fake_details_exec)

    errors = []
    load_wrapper_busy(ui, "physio", None, errors.append)

    assert len(errors) == 1
    assert isinstance(errors[0], ValueError)
    assert "sampling rate" in str(errors[0])
