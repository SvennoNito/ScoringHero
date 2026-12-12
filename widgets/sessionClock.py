"""Session clock in the right corner of the menu bar: how long the open recording has
been on screen (see GLOSSARY: Session clock). Importing a recording restarts it."""

from PySide6.QtCore import QElapsedTimer, Qt, QTimer
from PySide6.QtWidgets import QLabel

TOOLTIP = "Time spent on the open recording; restarts with every imported recording"


class SessionClock(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SessionClock")
        self.setToolTip(TOOLTIP)
        self.setAlignment(Qt.AlignVCenter | Qt.AlignRight)
        self.setContentsMargins(0, 0, 8, 0)
        self._elapsed = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._show_time)
        self.setText("00:00:00")
        self.setVisible(False)

    def restart(self):
        """A recording was imported: count from zero."""
        self._elapsed.restart()
        self.setVisible(True)
        self._show_time()
        self._timer.start()

    def _show_time(self):
        seconds = self._elapsed.elapsed() // 1000
        self.setText(f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}")
