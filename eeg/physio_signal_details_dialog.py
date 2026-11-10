"""Sampling-rate + channel-name(s) prompt for a Signal .tsv.gz file with no sidecar
JSON: asked once Signal is chosen in PhysioSignalOrEventDialog, one dialog for both
fields, with defaults derived from the file's own column count and filename (see
eeg.load_physio.default_signal_overrides)."""

from PySide6.QtGui import QDoubleValidator
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout


class PhysioSignalDetailsDialog(QDialog):
    """One sampling-rate field, plus one editable channel-name field per channel
    (pre-filled with `default_names`)."""

    def __init__(self, filename, default_names, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Signal File Details")
        n_channels = len(default_names)

        layout = QVBoxLayout()
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        layout.addWidget(QLabel(
            f"'{filename}' has no sidecar JSON. Enter its sampling rate and channel "
            f"name{'s' if n_channels != 1 else ''}:"
        ))

        rate_layout = QHBoxLayout()
        rate_layout.addWidget(QLabel("Sampling rate (Hz):"))
        self._rate_edit = QLineEdit()
        self._rate_edit.setValidator(QDoubleValidator(0.0001, 1e9, 6, self._rate_edit))
        rate_layout.addWidget(self._rate_edit)
        layout.addLayout(rate_layout)

        self._name_edits = []
        for default_name in default_names:
            row = QHBoxLayout()
            row.addWidget(QLabel("Channel name:"))
            name_edit = QLineEdit(default_name)
            row.addWidget(name_edit)
            layout.addLayout(row)
            self._name_edits.append(name_edit)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch(1)
        import_btn = QPushButton("Import")
        import_btn.setDefault(True)
        cancel_btn = QPushButton("Cancel")
        import_btn.clicked.connect(self.accept)
        cancel_btn.clicked.connect(self.reject)
        btn_layout.addWidget(cancel_btn)
        btn_layout.addWidget(import_btn)
        layout.addLayout(btn_layout)

        self.setLayout(layout)

    def get_sampling_rate(self):
        """The entered sampling rate, or None if it's blank/not a valid number."""
        try:
            return float(self._rate_edit.text())
        except ValueError:
            return None

    def get_channel_names(self):
        return [edit.text() for edit in self._name_edits]
