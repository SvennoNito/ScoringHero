"""Standalone widget tests for PhysioSignalOrEventDialog (no recording loaded)."""

from PySide6.QtWidgets import QDialog, QLabel, QPushButton

from eeg.physio_signal_or_event_dialog import PhysioSignalOrEventDialog


def _buttons(dialog):
    return {btn.text(): btn for btn in dialog.findChildren(QPushButton)}


def test_dialog_shows_the_filename_in_its_prompt(unloaded_ui):
    dialog = PhysioSignalOrEventDialog("orphan.tsv.gz")
    texts = " ".join(label.text() for label in dialog.findChildren(QLabel))
    assert "orphan.tsv.gz" in texts


def test_dialog_choice_is_none_before_any_button_is_clicked(unloaded_ui):
    dialog = PhysioSignalOrEventDialog("orphan.tsv.gz")
    assert dialog.get_choice() is None


def test_clicking_signal_sets_the_choice_and_accepts(unloaded_ui):
    dialog = PhysioSignalOrEventDialog("orphan.tsv.gz")
    _buttons(dialog)["Signal"].click()
    assert dialog.get_choice() == "signal"
    assert dialog.result() == QDialog.Accepted


def test_clicking_event_sets_the_choice_and_accepts(unloaded_ui):
    dialog = PhysioSignalOrEventDialog("orphan.tsv.gz")
    _buttons(dialog)["Event"].click()
    assert dialog.get_choice() == "event"
    assert dialog.result() == QDialog.Accepted
