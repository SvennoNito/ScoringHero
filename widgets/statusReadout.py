from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QApplication, QLabel, QSizePolicy, QSpinBox, QStackedWidget

from style.roles import set_role
from widgets.stageBadge import StageBadge, stage_text_color, stage_tint


class _ClickableLabel(QLabel):
    clicked = Signal()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.isEnabled():
            self.clicked.emit()


class _EpochSpinBox(QSpinBox):
    cancelled = Signal()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.cancelled.emit()
        else:
            super().keyPressEvent(event)


class EpochCounter(QStackedWidget):
    """'Epoch 12 / 767'; a click turns it into a spin box to type an epoch number into.
    Enter (or leaving the box) jumps; the numbers are 1-based like the display."""

    epochChosen = Signal(int)
    editingDone = Signal()

    def __init__(self):
        super().__init__()
        self._epoch_number = 1
        self.label = _ClickableLabel("Epoch")
        self.label.setCursor(Qt.PointingHandCursor)
        self.label.setToolTip("Click to jump to an epoch")
        set_role(self.label, "epoch-readout")

        self.spin = _EpochSpinBox()
        self.spin.setMinimum(1)
        self.spin.setPrefix("Epoch ")
        self.spin.setKeyboardTracking(False)  # jump on Enter, not on every digit

        self.addWidget(self.label)
        self.addWidget(self.spin)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        self.setEnabled(False)

        self.label.clicked.connect(self._start_editing)
        self.spin.valueChanged.connect(self.epochChosen)
        self.spin.editingFinished.connect(self._stop_editing)
        self.spin.cancelled.connect(self._cancel_editing)

    def set_total(self, total):
        self.spin.setMaximum(total)
        self.spin.setSuffix(f" / {total}")

    def show_epoch(self, epoch):
        """Show the 0-based `epoch`."""
        self._epoch_number = epoch + 1
        self.label.setText(f"Epoch {epoch + 1} / {self.spin.maximum()}")

    def _start_editing(self):
        self.spin.blockSignals(True)
        self.spin.setValue(self._epoch_number)
        self.spin.blockSignals(False)
        self.setCurrentWidget(self.spin)
        self.spin.setFocus()
        self.spin.selectAll()

    def _stop_editing(self):
        self.setCurrentWidget(self.label)
        self.editingDone.emit()

    def _cancel_editing(self):
        self.spin.blockSignals(True)
        self.spin.setValue(self._epoch_number)
        self.spin.blockSignals(False)
        self._stop_editing()


class StatusReadout:
    """Fills the status bar: epoch, stage, comparison stage, confidence and clock time on
    the left; recording name and scoring state on the right. The stage is also shown by a
    StageBadge over the signal panel (optional, movable)."""

    def __init__(self, statusbar, signal_panel):
        self.epoch = EpochCounter()
        self.stage_badge = StageBadge(signal_panel)
        self.stage = QLabel()
        self.comparison = QLabel()
        self.confidence = QLabel()
        self.clock = QLabel()
        self.state = QLabel()
        self.file = QLabel()
        for widget in (self.epoch, self.stage, self.comparison, self.confidence, self.clock):
            statusbar.addWidget(widget)
        statusbar.addPermanentWidget(self.state)
        statusbar.addPermanentWidget(self.file)
        self._shown = None  # the state the labels already show
        self._shown_stage = object()  # the stage the stage label is coloured for

    def update(self, state):
        """Fill the readout from a `StatusBarState` (see utilities.epoch_status)."""
        if state == self._shown:
            return  # a stage edit and the repaint that follows it ask for the same state
        self._shown = state
        # Every label gets the application font explicitly: the ones restyled by set_role
        # below otherwise end up in a different size than the untouched ones. Setting it
        # again on every repaint would relayout the status bar for nothing.
        font = QApplication.font()
        for label in (self.stage, self.comparison, self.confidence, self.clock, self.state, self.file):
            if label.font() != font:
                label.setFont(font)
        status = state.status
        self.epoch.show_epoch(state.epoch)
        self.stage.setText(status.stage)
        # Restyling is a style-sheet reparse: only worth it when the stage, and with it
        # the colour, actually changed. Most repaints are a move to an epoch scored the
        # same way, or to an unscored one.
        if self._shown_stage != status.stage:
            self._shown_stage = status.stage
            self.stage.setStyleSheet(
                f"background: {stage_tint(status.stage)}; color: {stage_text_color(status.stage)};"
                "border-radius: 4px; padding: 0 8px; font-weight: 700;"
            )
        badge = self.stage_badge
        badge.setVisible(state.show_badge)
        badge.show_stage(
            status.stage, status.comparison_stage, status.disagrees,
            state.badge_position, state.badge_size,
        )
        self.comparison.setText(status.comparison or "")
        self.comparison.setVisible(status.comparison is not None)
        set_role(self.comparison, "comparison")
        self.confidence.setText(status.confidence)
        self.clock.setText(status.clock)

        labels = []
        if state.save_failed:
            labels.append("Unsaved changes")
        if state.comparison_label is not None:
            labels.append(state.comparison_label)
        self.state.setText(" · ".join(labels))
        self.state.setVisible(bool(labels))
        set_role(self.state, "error" if state.save_failed else None)
        self.file.setText(state.files)
