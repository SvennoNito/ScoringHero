"""Continuous navigation slider under the signal panel: drags the displayed window
smoothly through the recording instead of jumping from epoch to epoch."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QSlider

TOOLTIP = (
    "<b>Continuous scrolling</b><br>"
    "<i>Moves the signal panel smoothly through the recording</i><br>"
    "Drag to scroll by seconds; the slider returns to the middle when released.<br>"
    "[Shift] + \u2190/\u2192 scrolls by one second, arrow keys and stage keys snap "
    "back onto the epoch grid."
)

STEPS_PER_SECOND = 20  # slider resolution: 50 ms per step


class NavigationSlider(QSlider):
    """Horizontal slider whose middle (0) is the epoch-aligned window. Its value is the
    view offset in slider steps; `offsetChanged` reports it in seconds."""

    offsetChanged = Signal(float)
    released = Signal()

    def __init__(self, centralWidget):
        super().__init__(Qt.Horizontal, centralWidget)
        self.setObjectName("NavigationSlider")
        self.setFocusPolicy(Qt.NoFocus)
        self.setToolTip(TOOLTIP)
        self.setEnabled(False)
        self.set_epoch_length(30)
        self.valueChanged.connect(lambda value: self.offsetChanged.emit(value / STEPS_PER_SECOND))
        self.sliderReleased.connect(self.released)

    def set_epoch_length(self, epoch_length_s):
        """One epoch length of scrolling to each side."""
        span = int(epoch_length_s * STEPS_PER_SECOND)
        self.blockSignals(True)
        self.setRange(-span, span)
        self.setSingleStep(STEPS_PER_SECOND)
        self.setPageStep(5 * STEPS_PER_SECOND)
        self.setValue(0)
        self.blockSignals(False)

    def show_offset(self, offset_s):
        """Put the handle where the view is, without asking for another redraw."""
        self.blockSignals(True)
        self.setValue(int(round(offset_s * STEPS_PER_SECOND)))
        self.blockSignals(False)
