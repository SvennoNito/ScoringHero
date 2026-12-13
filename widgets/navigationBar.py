"""Navigation bar under the signal panel: a scroll bar over the whole recording. Its
value is the first displayed second, its handle covers the displayed window, so the
handle shows where in the night the panel looks and how much of it is displayed."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QScrollBar

TOOLTIP = (
    "<b>Position in the recording</b><br>"
    "<i>The handle is the displayed window, the bar is the whole night</i><br>"
    "Drag to scroll continuously; the left end is the first epoch, the right end the "
    "last.<br>"
    "[Shift] + \u2190/\u2192 scrolls by one second, [Shift] + drag on the panel scrolls "
    "it with the hand cursor, arrow keys and stage keys snap back onto the epoch grid."
)

STEPS_PER_SECOND = 20  # resolution: 50 ms per step


class NavigationBar(QScrollBar):
    """Horizontal scroll bar whose value is the first displayed second;
    `positionChanged` reports it in seconds."""

    positionChanged = Signal(float)
    released = Signal()

    def __init__(self, centralWidget):
        super().__init__(Qt.Horizontal, centralWidget)
        self.setObjectName("NavigationBar")
        self.setFocusPolicy(Qt.NoFocus)
        self.setToolTip(TOOLTIP)
        self.setEnabled(False)
        self.set_span(30.0, 30.0)
        self.valueChanged.connect(lambda value: self.positionChanged.emit(value / STEPS_PER_SECOND))
        self.sliderReleased.connect(self.released)

    def set_span(self, recording_s, window_s):
        """`recording_s` long in total, `window_s` of it displayed: the scrollable range
        is everything that cannot be displayed at once, the handle covers the window."""
        window = max(1, int(round(window_s * STEPS_PER_SECOND)))
        total = max(window, int(round(recording_s * STEPS_PER_SECOND)))
        value = self.value()
        self.blockSignals(True)
        self.setRange(0, total - window)
        self.setPageStep(window)
        self.setSingleStep(STEPS_PER_SECOND)
        self.setValue(min(value, total - window))
        self.blockSignals(False)

    def show_position(self, start_s):
        """Put the handle where the view is, without asking for another redraw."""
        self.blockSignals(True)
        self.setValue(int(round(start_s * STEPS_PER_SECOND)))
        self.blockSignals(False)
