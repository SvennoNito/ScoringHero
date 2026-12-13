"""Slot assignment for parsed physio Event files: one dialog row per distinct value
found in the data, each assignable to an Event slot with an editable label (or 'Skip')."""

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from scoring_model.event_records import add_records, physio_event_records
from scoring_model.events import N_SLOTS


def _occurrence_count(entry):
    """How many events of this kind the file holds: physio entries carry `onsets`,
    BrainVision marker kinds carry `spans`."""
    occurrences = getattr(entry, "onsets", None)
    if occurrences is None:
        occurrences = getattr(entry, "spans", ())
    return len(occurrences)


class PhysioEventAssignmentDialog(QDialog):
    """One row per event value (anything with `value` and `default_label`): an Import
    checkbox, the value, how many times it occurs, an editable label (default =
    `entry.default_label`) and an Event-slot dropdown (Skip, A, F1..F12; default = next
    unused slot in order of first appearance, starting at F1 -- slot 0/"A" is never
    auto-assigned). Only checked rows are imported. `title` and `intro` name where the
    events come from."""

    DEFAULT_INTRO = (
        "The selected file(s) contain event markers.\n"
        "Assign each distinct value to an event slot (or 'Skip' to ignore it):\n"
        "Only slot A makes ScoringHero treat the covered epochs as artefacts."
    )

    def __init__(self, entries, parent=None, title="Assign Physio Events to Slots", intro=None):
        super().__init__(parent)
        self.setWindowTitle(title)

        outer_layout = QVBoxLayout()
        outer_layout.setContentsMargins(16, 16, 16, 16)
        outer_layout.setSpacing(10)
        outer_layout.addWidget(QLabel(intro or self.DEFAULT_INTRO))

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner_widget = QWidget()
        grid = QGridLayout(inner_widget)
        for column, heading in enumerate(("Import", "Marker", "Count", "Label", "Slot")):
            header = QLabel(heading)
            header.setStyleSheet("font-weight: bold;")
            grid.addWidget(header, 0, column)
        grid.setColumnStretch(3, 1)

        options = ["Skip", "A"] + [f"F{i}" for i in range(1, N_SLOTS)]
        self._rows = []
        for i, entry in enumerate(entries):
            check = QCheckBox()
            check.setChecked(True)
            check.setToolTip("Import this event kind")
            grid.addWidget(check, i + 1, 0)
            grid.addWidget(QLabel(str(entry.value)), i + 1, 1)
            grid.addWidget(QLabel(str(_occurrence_count(entry))), i + 1, 2)
            label_edit = QLineEdit(str(entry.default_label))
            grid.addWidget(label_edit, i + 1, 3)
            combo = QComboBox()
            combo.addItems(options)
            if i < N_SLOTS - 1:  # auto-assign F1.. in order of first appearance; slot 0/A is never a default
                combo.setCurrentIndex(i + 2)
            grid.addWidget(combo, i + 1, 4)
            check.toggled.connect(label_edit.setEnabled)
            check.toggled.connect(combo.setEnabled)
            self._rows.append((entry.value, combo, label_edit, check))

        grid.setRowStretch(len(entries) + 1, 1)
        scroll.setWidget(inner_widget)
        outer_layout.addWidget(scroll)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch(1)
        import_btn = QPushButton("Import")
        import_btn.setDefault(True)
        skip_btn = QPushButton("Skip All")
        import_btn.clicked.connect(self.accept)
        skip_btn.clicked.connect(self.reject)
        btn_layout.addWidget(skip_btn)
        btn_layout.addWidget(import_btn)
        outer_layout.addLayout(btn_layout)

        self.setLayout(outer_layout)
        self.resize(560, min(110 + 40 * len(entries), 500))

    def get_mapping(self):
        """Returns {value: (slot, label)} for every checked row not set to 'Skip'."""
        mapping = {}
        for value, combo, label_edit, check in self._rows:
            text = combo.currentText()
            if not check.isChecked() or text == "Skip":
                continue
            slot = 0 if text == "A" else int(text[1:])  # A -> 0, F1 -> 1, F12 -> 12
            mapping[value] = (slot, label_edit.text())
        return mapping


def ask_physio_event_records(event_values, epoch_length_s):
    """Run the slot-assignment dialog for a batch's parsed physio Event values and
    return the chosen event records. Empty when there are no event values, when the
    user skips every row, or when the dialog is cancelled; the caller decides how the
    records reach the recording's events."""
    if not event_values:
        return []
    dialog = PhysioEventAssignmentDialog(event_values)
    if not dialog.exec():
        return []
    mapping = dialog.get_mapping()
    records = []
    for entry in event_values:
        target = mapping.get(entry.value)
        if target is None:
            continue
        slot, label = target
        records += physio_event_records(entry.onsets, slot, label, epoch_length_s)
    return records
