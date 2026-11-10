"""Slot assignment for parsed physio Event files: one dialog row per distinct value
found in the data, each assignable to an Event slot with an editable label (or 'Skip')."""

from PySide6.QtWidgets import (
    QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QScrollArea, QVBoxLayout, QWidget,
)

from scoring_model.event_records import add_records, physio_event_records
from scoring_model.events import N_SLOTS


class PhysioEventAssignmentDialog(QDialog):
    """One row per EventValue: an Event-slot dropdown (Skip, F0..F12; default = next
    unused slot in order of first appearance) and an editable label (default =
    `entry.default_label`)."""

    def __init__(self, entries, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Assign Physio Events to Slots")

        outer_layout = QVBoxLayout()
        outer_layout.setContentsMargins(16, 16, 16, 16)
        outer_layout.setSpacing(10)
        outer_layout.addWidget(QLabel(
            "The selected file(s) contain event markers.\n"
            "Assign each distinct value to an event slot (or 'Skip' to ignore it):"
        ))

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner_widget = QWidget()
        inner_layout = QVBoxLayout(inner_widget)

        options = ["Skip"] + [f"F{i}" for i in range(N_SLOTS)]
        self._rows = []
        for i, entry in enumerate(entries):
            row = QHBoxLayout()
            row.addWidget(QLabel(str(entry.value)))
            label_edit = QLineEdit(str(entry.default_label))
            row.addWidget(label_edit)
            combo = QComboBox()
            combo.addItems(options)
            if i < N_SLOTS:  # auto-assign in order of first appearance, one slot each
                combo.setCurrentIndex(i + 1)
            row.addWidget(combo)
            inner_layout.addLayout(row)
            self._rows.append((entry.value, combo, label_edit))

        inner_layout.addStretch()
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
        self.resize(420, min(80 + 40 * len(entries), 500))

    def get_mapping(self):
        """Returns {value: (slot, label)} for every row not set to 'Skip'."""
        mapping = {}
        for value, combo, label_edit in self._rows:
            text = combo.currentText()
            if text == "Skip":
                continue
            slot = int(text[1:])  # F0 -> 0, F12 -> 12
            mapping[value] = (slot, label_edit.text())
        return mapping


def assign_physio_events(ui, event_values, epoch_length_s):
    """Run the slot-assignment dialog for a batch's parsed physio Event values and add
    the chosen records to `ui.events`. No-op if there are no event values; adds nothing
    if the user skips every row or cancels the dialog."""
    if not event_values:
        return
    dialog = PhysioEventAssignmentDialog(event_values)
    if not dialog.exec():
        return
    mapping = dialog.get_mapping()
    records = []
    for entry in event_values:
        target = mapping.get(entry.value)
        if target is None:
            continue
        slot, label = target
        records += physio_event_records(entry.onsets, slot, label, epoch_length_s)
    add_records(ui.events, records)
