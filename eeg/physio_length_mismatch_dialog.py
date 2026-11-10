"""Truncate-or-extend choice for an Add signal batch whose resulting length differs
from the open recording's own (see ticket #114): the incoming batch can either be cut
down to the recording's current length, or the recording grown to the batch's length
(the new epochs starting out unscored)."""

from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout


class PhysioLengthMismatchDialog(QDialog):
    """Names both lengths in epochs and asks whether to truncate the incoming batch to
    the recording's current length or extend the recording to the batch's length.
    `get_choice()` returns "truncate" or "extend" once one of the two buttons has been
    clicked (None otherwise, e.g. after the dialog is cancelled/closed without a
    choice)."""

    def __init__(self, existing_epochs, new_epochs, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Signal Length Mismatch")
        self._choice = None

        layout = QVBoxLayout()
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        layout.addWidget(QLabel(
            f"The new signal(s) resolve to {new_epochs} epochs, but the open recording "
            f"is {existing_epochs} epochs long.\n"
            "Truncate the new signal(s) to the recording's current length, or extend "
            "the recording to the new signal(s)' length? Epochs added by extending "
            "start out unscored."
        ))

        btn_layout = QHBoxLayout()
        btn_layout.addStretch(1)
        truncate_btn = QPushButton("Truncate")
        extend_btn = QPushButton("Extend")
        extend_btn.setDefault(True)
        truncate_btn.clicked.connect(self._choose_truncate)
        extend_btn.clicked.connect(self._choose_extend)
        btn_layout.addWidget(truncate_btn)
        btn_layout.addWidget(extend_btn)
        layout.addLayout(btn_layout)

        self.setLayout(layout)

    def _choose_truncate(self):
        self._choice = "truncate"
        self.accept()

    def _choose_extend(self):
        self._choice = "extend"
        self.accept()

    def get_choice(self):
        return self._choice
