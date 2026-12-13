"""Physio Event import glue: new-recording rejection of event-only batches (at the
eeg.load_wrapper call site) and slot-assignment placement of the resulting point events
relative to the batch's shared timestamp anchor (ask_physio_event_records, whose records the function
eeg.load_wrapper._show_loaded calls once ui.events exists)."""

import gzip
import json
from types import SimpleNamespace

import pytest

import eeg.physio_event_assignment_dialog as physio_dialog_module
from eeg.load_physio import EventValue, load_physio_batch
from eeg.load_wrapper import load_wrapper
from eeg.physio_event_assignment_dialog import ask_physio_event_records
from scoring_model.event_records import add_records
from scoring_model.events import Events


def _write_physio_event(directory, name, categorical_column, rows, levels=None):
    sidecar = {"Columns": ["onset", categorical_column]}
    if levels is not None:
        sidecar["Levels"] = levels
    with open(directory / f"{name}.json", "w", encoding="utf-8") as f:
        json.dump(sidecar, f)
    with gzip.open(directory / f"{name}.tsv.gz", "wt") as f:
        for row in rows:
            f.write("\t".join(str(v) for v in row) + "\n")
    return str(directory / f"{name}.tsv.gz")


def test_event_only_batch_for_new_recording_is_rejected_with_explanatory_error(tmp_path, unloaded_ui):
    ui = unloaded_ui
    primary = _write_physio_event(
        tmp_path, "markers", "trial_type", [[0.0, "loud"], [1.0, "soft"]],
    )
    ui.filename = primary[: -len(".tsv.gz")]

    with pytest.raises(ValueError, match="signal file"):
        load_wrapper(ui, "physio")


def test_batch_parses_event_values_usable_by_the_slot_assignment(tmp_path):
    """load_physio_batch's event_values feed straight into the slot assignment: this
    checks the two pieces agree on shape."""
    path = _write_physio_event(
        tmp_path, "markers", "trial_type",
        [[5.0, "loud"], [35.0, "soft"]],
        levels={"loud": "Loud tone", "soft": "Soft tone"},
    )
    _, srate, _, _, event_values = load_physio_batch([path])
    assert srate is None
    assert [e.value for e in event_values] == ["loud", "soft"]


def test_physio_event_records_place_100ms_point_events_at_the_chosen_slots(unloaded_ui, monkeypatch):
    """The function eeg.load_wrapper._show_loaded calls after building ui.events: runs
    the slot-assignment dialog and adds the resulting point events."""
    ui = SimpleNamespace(events=Events(30, 10))
    event_values = [
        EventValue("loud", "Loud tone", [5.0, 65.0]),
        EventValue("soft", "Soft tone", [35.0]),
    ]
    monkeypatch.setattr(physio_dialog_module.PhysioEventAssignmentDialog, "exec", lambda self: True)
    add_records(ui.events, ask_physio_event_records(event_values, epoch_length_s=30))

    # default mapping: first distinct value -> slot 1, second -> slot 2 (slot 0/A is
    # never auto-assigned: it's the artefact slot)
    assert ui.events.label(1) == "Loud tone"
    assert ui.events.spans(1) == [[5.0, 5.1], [65.0, 65.1]]
    assert ui.events.label(2) == "Soft tone"
    assert ui.events.spans(2) == [[35.0, 35.1]]


def test_physio_event_records_are_empty_when_the_user_skips_all(unloaded_ui, monkeypatch):
    ui = SimpleNamespace(events=Events(30, 10))
    event_values = [EventValue("loud", "Loud tone", [5.0])]
    monkeypatch.setattr(physio_dialog_module.PhysioEventAssignmentDialog, "exec", lambda self: False)
    add_records(ui.events, ask_physio_event_records(event_values, epoch_length_s=30))
    assert all(ui.events.spans(slot) == [] for slot in range(13))


def test_physio_event_records_are_empty_with_no_values_with_no_event_values(unloaded_ui):
    ui = SimpleNamespace(events=Events(30, 10))
    add_records(ui.events, ask_physio_event_records([], epoch_length_s=30))
    assert all(ui.events.spans(slot) == [] for slot in range(13))
