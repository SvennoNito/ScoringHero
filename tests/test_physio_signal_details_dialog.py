"""Standalone widget tests for PhysioSignalDetailsDialog (no recording loaded)."""

from eeg.physio_signal_details_dialog import PhysioSignalDetailsDialog


def test_dialog_prefills_a_single_channel_name_field_with_the_given_default(unloaded_ui):
    dialog = PhysioSignalDetailsDialog("bvp.tsv.gz", ["bvp"])
    assert dialog.get_channel_names() == ["bvp"]


def test_dialog_prefills_multiple_channel_name_fields_with_the_given_defaults(unloaded_ui):
    dialog = PhysioSignalDetailsDialog("acc.tsv.gz", ["acc_1", "acc_2", "acc_3"])
    assert dialog.get_channel_names() == ["acc_1", "acc_2", "acc_3"]


def test_dialog_sampling_rate_is_invalid_until_entered(unloaded_ui):
    dialog = PhysioSignalDetailsDialog("bvp.tsv.gz", ["bvp"])
    assert dialog.get_sampling_rate() is None


def test_dialog_channel_names_are_editable(unloaded_ui):
    dialog = PhysioSignalDetailsDialog("bvp.tsv.gz", ["bvp"])
    dialog._name_edits[0].setText("custom_name")
    assert dialog.get_channel_names() == ["custom_name"]


def test_dialog_reads_the_entered_sampling_rate(unloaded_ui):
    dialog = PhysioSignalDetailsDialog("bvp.tsv.gz", ["bvp"])
    dialog._rate_edit.setText("64")
    assert dialog.get_sampling_rate() == 64.0
