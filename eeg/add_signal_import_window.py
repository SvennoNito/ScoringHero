import os
from PySide6.QtWidgets import QFileDialog, QMessageBox
from .load_wrapper import add_signal_wrapper_busy


def add_signal_import_window(ui):
    """File dialog for "Add signal...": appends a physio (.tsv.gz) Signal/Event batch
    onto the already-open recording, unlike Load signal's eeg_import_window, which
    replaces it. The open recording's own file identity (ui.filename) is untouched."""
    filenames, _ = QFileDialog.getOpenFileNames(
        None, "Add Signal File(s)", ui.default_data_path, "*.tsv.gz"
    )
    if not filenames:
        return

    ui.default_data_path = os.path.dirname(filenames[0])

    def on_error(e):
        QMessageBox.critical(None, "Add signal error", str(e))

    add_signal_wrapper_busy(ui, filenames, on_error)
