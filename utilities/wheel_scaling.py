"""Mouse wheel over the signal panel: raise or lower the scaling factor of every
channel at once (see GLOSSARY: Scaling factor), or with [Ctrl] held, shorten or
lengthen the displayed window.

The plain wheel changes the same per-channel `Scaling_factor` the configuration window
shows. The repaint is immediate; writing the configuration file is delayed until the
wheel stands still. [Ctrl]+wheel only changes how much signal is drawn around the epoch
(utilities.navigation): the epoch grid and the scoring are untouched, and the next
staging or arrow key snaps the window back to the configured epoch length.
"""

from PySide6.QtCore import QEvent, QObject, QTimer, Qt

from config.write_configuration import save_configuration
from utilities.navigation import ZOOM_STEP


STEP = 1.15  # amplitude factor per wheel notch
MIN_FACTOR = 1
MAX_FACTOR = 100000
SAVE_DELAY_MS = 600


class WheelScaling(QObject):
    """Event filter on the panel that lies over the signal plot (the drawing overlay),
    which is the widget the wheel events reach."""

    def __init__(self, ui):
        super().__init__(ui.PaintEventWidget)
        self._ui = ui
        self._save = QTimer(self)
        self._save.setSingleShot(True)
        self._save.setInterval(SAVE_DELAY_MS)
        self._save.timeout.connect(lambda: save_configuration(ui))

    def eventFilter(self, obj, event):
        if (event.type() != QEvent.Type.Wheel
                or getattr(self._ui, "eeg_data_display", None) is None):
            return False
        notches = event.angleDelta().y() / 120
        if not notches:
            return False
        if event.modifiers() & Qt.ControlModifier:
            self._ui.navigation.zoom_view(ZOOM_STEP ** -notches)  # wheel up: shorter window
            return True
        self._scale(STEP ** notches)
        return True

    def _scale(self, factor):
        for channel in self._ui.config[1]:
            scaled = channel["Scaling_factor"] * factor
            channel["Scaling_factor"] = round(min(max(scaled, MIN_FACTOR), MAX_FACTOR), 2)
        self._ui.navigation.paint()
        self._save.start()


def install_wheel_scaling(ui):
    """Let the wheel scale the signal panel; the filter lives as long as the panel."""
    ui.wheel_scaling = WheelScaling(ui)
    ui.PaintEventWidget.installEventFilter(ui.wheel_scaling)
