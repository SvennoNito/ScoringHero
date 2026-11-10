"""Signal-or-Event choice for a .tsv.gz file with no sidecar JSON at all: the one case
classify_physio_file can't resolve on its own (a sidecar's rate key or onset+categorical
shape normally decides this automatically)."""

from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout


class PhysioSignalOrEventDialog(QDialog):
    """Asks whether a sidecar-less .tsv.gz file holds continuous Signal channels or
    categorical Event markers. `get_choice()` returns "signal" or "event" once one of
    the two buttons has been clicked (None otherwise, e.g. after the dialog is
    cancelled/closed without a choice)."""

    def __init__(self, filename, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Signal or Event File?")
        self._choice = None

        layout = QVBoxLayout()
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        layout.addWidget(QLabel(
            f"'{filename}' has no sidecar JSON, so ScoringHero can't tell whether it "
            "holds continuous signal channels or categorical event markers.\n"
            "Which is it?"
        ))

        btn_layout = QHBoxLayout()
        btn_layout.addStretch(1)
        event_btn = QPushButton("Event")
        signal_btn = QPushButton("Signal")
        signal_btn.setDefault(True)
        event_btn.clicked.connect(self._choose_event)
        signal_btn.clicked.connect(self._choose_signal)
        btn_layout.addWidget(event_btn)
        btn_layout.addWidget(signal_btn)
        layout.addLayout(btn_layout)

        self.setLayout(layout)

    def _choose_signal(self):
        self._choice = "signal"
        self.accept()

    def _choose_event(self):
        self._choice = "event"
        self.accept()

    def get_choice(self):
        return self._choice
