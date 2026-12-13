"""Standalone widget tests for PhysioEventAssignmentDialog (no recording loaded)."""

from PySide6.QtWidgets import QLabel

from eeg.load_physio import EventValue
from eeg.physio_event_assignment_dialog import PhysioEventAssignmentDialog
from scoring_model.events import N_SLOTS


def _entries():
    return [
        EventValue("loud", "Loud tone", [0.0, 2.0]),
        EventValue("soft", "Soft tone", [1.0]),
        EventValue("unlisted", "unlisted", [3.0]),
    ]


def test_dialog_lists_every_distinct_value_even_if_not_in_levels(unloaded_ui):
    dialog = PhysioEventAssignmentDialog(_entries())
    assert [row[0] for row in dialog._rows] == ["loud", "soft", "unlisted"]


def test_dialog_label_defaults_come_from_levels_else_the_raw_value(unloaded_ui):
    dialog = PhysioEventAssignmentDialog(_entries())
    texts = {value: label_edit.text() for value, _, label_edit, _ in dialog._rows}
    assert texts == {"loud": "Loud tone", "soft": "Soft tone", "unlisted": "unlisted"}


def test_dialog_defaults_each_row_to_the_next_unused_slot_in_order_starting_at_f1(unloaded_ui):
    dialog = PhysioEventAssignmentDialog(_entries())
    defaults = [combo.currentText() for _, combo, _, _ in dialog._rows]
    assert defaults == ["F1", "F2", "F3"]


def test_dialog_never_auto_assigns_slot_a_the_artefact_slot(unloaded_ui):
    dialog = PhysioEventAssignmentDialog(_entries())
    defaults = [combo.currentText() for _, combo, _, _ in dialog._rows]
    assert "A" not in defaults


def test_dialog_label_is_editable_and_mapping_reflects_edits(unloaded_ui):
    dialog = PhysioEventAssignmentDialog(_entries())
    _, combo, label_edit, _ = dialog._rows[0]
    label_edit.setText("Loud stimulus")
    combo.setCurrentText("F5")
    mapping = dialog.get_mapping()
    assert mapping["loud"] == (5, "Loud stimulus")


def test_dialog_skip_option_excludes_the_value_from_the_mapping(unloaded_ui):
    dialog = PhysioEventAssignmentDialog(_entries())
    _, combo, _, _ = dialog._rows[1]
    combo.setCurrentText("Skip")
    mapping = dialog.get_mapping()
    assert "soft" not in mapping
    assert set(mapping) == {"loud", "unlisted"}


def test_rows_are_checked_by_default_so_every_kind_is_imported(unloaded_ui):
    dialog = PhysioEventAssignmentDialog(_entries())
    assert all(check.isChecked() for *_, check in dialog._rows)
    assert set(dialog.get_mapping()) == {"loud", "soft", "unlisted"}


def test_unchecking_a_row_excludes_only_that_kind_from_the_mapping(unloaded_ui):
    dialog = PhysioEventAssignmentDialog(_entries())
    dialog._rows[1][3].setChecked(False)
    assert set(dialog.get_mapping()) == {"loud", "unlisted"}


def test_unchecking_a_row_disables_its_label_and_slot_controls(unloaded_ui):
    dialog = PhysioEventAssignmentDialog(_entries())
    _, combo, label_edit, check = dialog._rows[0]
    check.setChecked(False)
    assert not combo.isEnabled() and not label_edit.isEnabled()


def test_dialog_shows_how_often_each_value_occurs(unloaded_ui):
    dialog = PhysioEventAssignmentDialog(_entries())
    texts = [label.text() for label in dialog.findChildren(QLabel)]
    assert "Count" in texts
    # "loud" occurs twice, the other two once each
    assert texts.count("2") == 1 and texts.count("1") == 2


def test_dialog_offers_skip_a_and_f1_through_f12(unloaded_ui):
    dialog = PhysioEventAssignmentDialog(_entries())
    _, combo, _, _ = dialog._rows[0]
    options = [combo.itemText(i) for i in range(combo.count())]
    assert options == ["Skip", "A"] + [f"F{i}" for i in range(1, N_SLOTS)]


def test_dialog_warns_that_slot_a_marks_epochs_as_artefacts(unloaded_ui):
    dialog = PhysioEventAssignmentDialog(_entries())
    texts = " ".join(label.text() for label in dialog.findChildren(QLabel))
    assert "artefact" in texts and "A" in texts


def test_mapping_slot_a_resolves_to_slot_zero(unloaded_ui):
    dialog = PhysioEventAssignmentDialog(_entries())
    _, combo, _, _ = dialog._rows[0]
    combo.setCurrentText("A")
    mapping = dialog.get_mapping()
    assert mapping["loud"][0] == 0
