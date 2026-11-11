"""Event import and export dialogs on `loaded_ui`."""

import json
import os

import scoring.scoring_export_window as export_module
import scoring.scoring_import_window as import_module
from scoring.scoring_import_window import _replace_with_records
from scoring_model.event_records import add_records, artefact_flag_records, sleeptrip_event_records


def _epolen(ui):
    return ui.config[0]["Epoch_length_s"]


def test_artefact_flags_into_slot0_mark_unclean_and_other_slot_does_not(loaded_ui):
    ui, e = loaded_ui, _epolen(loaded_ui)
    flags = [0, 1, 1] + [0] * (ui.numepo - 3)
    ui.edit_events(lambda ev: ev.clear(0))
    ui.edit_events(lambda ev: add_records(ev, artefact_flag_records(flags, 0, "Artifact", e)))
    assert ui.events.artefact_epochs() == {1, 2}
    assert not ui.scoring.clean(1) and not ui.scoring.clean(2) and ui.scoring.clean(0)
    ui.edit_events(lambda ev: ev.clear(0))
    ui.edit_events(lambda ev: add_records(ev, artefact_flag_records(flags, 3, "F3", e)))
    assert ui.events.count(3) == 1 and ui.scoring.clean(1)


def test_sleeptrip_events_land_in_slot(loaded_ui):
    ui, e = loaded_ui, _epolen(loaded_ui)
    raw = [{"event": "x", "start": 0, "stop": e}]
    ui.edit_events(lambda ev: add_records(ev, sleeptrip_event_records(raw, 2, "x", e)))
    assert ui.events.label(2) == "x" and ui.events.spans(2) == [[0, e]]
    assert json.load(open(f"{ui.filename}.scoring.json"))[1]


def test_sleeptrip_import_replaces_existing_events_and_syncs_slot0(loaded_ui):
    ui, e = loaded_ui, _epolen(loaded_ui)
    ui.edit_events(lambda ev: ev.add(0, [(0, e)]))
    ui.edit_events(lambda ev: ev.add(5, [(e, 2 * e)]))
    assert not ui.scoring.clean(0)
    raw = [{"event": "x", "start": 2 * e, "stop": 3 * e}]
    records = sleeptrip_event_records(raw, 2, "x", e)
    ui.edit_events(lambda ev: _replace_with_records(ev, records))
    assert ui.events.spans(2) == [[2 * e, 3 * e]]
    assert ui.events.count(0) == 0 and ui.events.count(5) == 0
    assert ui.scoring.clean(0)


def test_cancelled_export_keeps_name_and_writes_nothing(loaded_ui, monkeypatch):
    ui = loaded_ui
    name = ui.filename
    monkeypatch.setattr(export_module.QFileDialog, "getSaveFileName", lambda *a, **k: ("", ""))
    monkeypatch.setattr(ui, "save_scoring", lambda: (_ for _ in ()).throw(AssertionError("wrote")))
    export_module.scoring_export_window(ui)
    assert ui.filename == name


def test_epoch_dialog_says_only_slot0_marks_artefacts(loaded_ui):
    d = import_module.EpochEventImportDialog()
    texts = " ".join(label.text() for label in d.findChildren(import_module.QLabel))
    assert "artefact" in texts and "slot 0" in texts


def test_load_scoring_of_scoring_json_then_edit_has_no_double_suffix(loaded_ui, monkeypatch):
    ui, e = loaded_ui, _epolen(loaded_ui)
    path = f"{ui.filename}.scoring.json"
    monkeypatch.setattr(import_module.QFileDialog, "getOpenFileName", lambda *a, **k: (path, ""))
    import_module.scoring_import_window(ui, "scoringhero")
    assert ui.filename == path[: -len(".scoring.json")]
    ui.edit_events(lambda ev: add_records(ev, artefact_flag_records([1] + [0] * (ui.numepo - 1), 1, "F1", e)))
    assert os.path.exists(f"{ui.filename}.scoring.json")
    assert not os.path.exists(f"{ui.filename}.scoring.scoring.json")


def test_load_scoring_of_legacy_json_then_edit_migrates_to_scoring_json(loaded_ui, monkeypatch, tmp_path):
    ui, e = loaded_ui, _epolen(loaded_ui)
    legacy_path = str(tmp_path / "legacy.json")
    records = [{"stage": "Wake"} for _ in range(ui.numepo)]
    with open(legacy_path, "w") as f:
        json.dump([records, []], f)
    legacy_bytes_before = open(legacy_path, "rb").read()
    monkeypatch.setattr(import_module.QFileDialog, "getOpenFileName", lambda *a, **k: (legacy_path, ""))
    import_module.scoring_import_window(ui, "scoringhero")
    assert ui.filename == legacy_path[: -len(".json")]
    ui.edit_events(lambda ev: add_records(ev, artefact_flag_records([1] + [0] * (ui.numepo - 1), 1, "F1", e)))
    assert os.path.exists(f"{ui.filename}.scoring.json")
    assert open(legacy_path, "rb").read() == legacy_bytes_before  # legacy file untouched


def test_write_scoring_file_filter_is_valid_and_default_name_is_scoring_json(loaded_ui, monkeypatch):
    ui = loaded_ui
    captured = {}

    def fake_get_save(*a, **k):
        captured["default_name"] = a[2]
        captured["filter"] = a[3]
        return (a[2], "")

    monkeypatch.setattr(export_module.QFileDialog, "getSaveFileName", fake_get_save)
    export_module.scoring_export_window(ui)
    assert captured["default_name"].endswith(".scoring.json")
    assert "*.scoring.json" in captured["filter"] and "*.json" in captured["filter"]


def test_write_scoring_file_round_trips_user_chosen_scoring_json_name(loaded_ui, monkeypatch, tmp_path):
    ui = loaded_ui
    chosen = str(tmp_path / "chosen.scoring.json")
    monkeypatch.setattr(export_module.QFileDialog, "getSaveFileName", lambda *a, **k: (chosen, ""))
    export_module.scoring_export_window(ui)
    assert ui.filename == str(tmp_path / "chosen")
    assert os.path.exists(chosen)


def test_write_scoring_file_round_trips_user_chosen_legacy_json_name(loaded_ui, monkeypatch, tmp_path):
    ui = loaded_ui
    chosen = str(tmp_path / "chosen.json")
    monkeypatch.setattr(export_module.QFileDialog, "getSaveFileName", lambda *a, **k: (chosen, ""))
    export_module.scoring_export_window(ui)
    assert ui.filename == str(tmp_path / "chosen")
    assert os.path.exists(str(tmp_path / "chosen.scoring.json"))
