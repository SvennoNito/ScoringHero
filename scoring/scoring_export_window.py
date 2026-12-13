import os
from PySide6.QtWidgets import QFileDialog, QMessageBox
from eeg.datatypes import scoring_path, strip_scoring_suffix
from scoring_model.formats import FORMATS
from scoring_model.provenance import next_meta


def scoring_export_window(ui):
    name_of_scoringfile, _ = QFileDialog.getSaveFileName(
        None, "Write scoring file", os.path.join(ui.default_data_path, os.path.basename(scoring_path(ui))),
        "*.scoring.json *.json",
    )
    if not name_of_scoringfile:
        return  # cancelled: nothing is written, the recording keeps its name
    ui.filename = strip_scoring_suffix(ui, name_of_scoringfile)
    ui.default_data_path = os.path.dirname(name_of_scoringfile)
    ui.save_scoring()


def export_scoring(ui, format_name):
    """Export the primary scoring in one of the FORMATS; the file dialog lives here."""
    fmt = FORMATS[format_name]
    extension = fmt.file_filter[1:]
    default_path = os.path.join(ui.default_data_path, f"{os.path.basename(ui.filename)}{extension}")
    path, _ = QFileDialog.getSaveFileName(
        None, f"Export {fmt.label}", default_path, f"{fmt.label} ({fmt.file_filter})"
    )
    if not path:
        return
    try:
        # A ScoringHero export is a scoring file too: stamp it with the running version.
        if format_name == "scoringhero":
            fmt.writer(ui.scoring, path, meta=next_meta())
        else:
            fmt.writer(ui.scoring, path)
    except Exception as e:
        QMessageBox.critical(ui, "Error", f"An error occurred while writing the export file\n{path}:\n\n{e}")
