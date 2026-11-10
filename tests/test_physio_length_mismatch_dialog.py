"""Standalone widget tests for PhysioLengthMismatchDialog (no recording loaded)."""

from PySide6.QtWidgets import QDialog, QLabel, QPushButton

from eeg.physio_length_mismatch_dialog import PhysioLengthMismatchDialog


def _buttons(dialog):
    return {btn.text(): btn for btn in dialog.findChildren(QPushButton)}


def test_dialog_names_both_lengths_in_its_prompt(unloaded_ui):
    dialog = PhysioLengthMismatchDialog(10, 15)
    texts = " ".join(label.text() for label in dialog.findChildren(QLabel))
    assert "10" in texts and "15" in texts


def test_dialog_choice_is_none_before_any_button_is_clicked(unloaded_ui):
    dialog = PhysioLengthMismatchDialog(10, 15)
    assert dialog.get_choice() is None


def test_clicking_truncate_sets_the_choice_and_accepts(unloaded_ui):
    dialog = PhysioLengthMismatchDialog(10, 15)
    _buttons(dialog)["Truncate"].click()
    assert dialog.get_choice() == "truncate"
    assert dialog.result() == QDialog.Accepted


def test_clicking_extend_sets_the_choice_and_accepts(unloaded_ui):
    dialog = PhysioLengthMismatchDialog(10, 15)
    _buttons(dialog)["Extend"].click()
    assert dialog.get_choice() == "extend"
    assert dialog.result() == QDialog.Accepted
