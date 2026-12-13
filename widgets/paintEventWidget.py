from PySide6.QtCore import Qt, QRect, Signal
from PySide6.QtWidgets import QWidget, QLabel, QVBoxLayout
from PySide6.QtGui import QPainter, QBrush, QColor, QFont



class PaintEventWidget(QWidget):
    """Overlay over the signal panel: draws the measurement rectangles and, with [Shift]
    held, drags the panel left and right (`pan_hooks`, set by setup_ui)."""

    changesMade = Signal()

    def __init__(self):
        super().__init__()
        self.brush = QBrush(QColor(10, 100, 10, 40))
        self.pan_hooks = None  # (offset_now, seconds_per_pixel, scroll_to, finish)
        self._pan = None  # (press x, offset at press) while dragging
        self.setMouseTracking(True)
        self.reset()
        self.setAutoFillBackground(False)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.rect_limits = self.rect()

        # Create a label to display the totalLength value
        self.length_text = QLabel(self)
        font = QFont()
        font.setBold(True)
        font.setWeight(QFont.Bold)
        self.length_text.setFont(font)
        self.length_text.setObjectName("totalLengthLabel")
        self.length_text.setAlignment(Qt.AlignRight | Qt.AlignTop)
        self.length_text.setText(f"Total Length: 0.00 s")
        self.length_text.setAttribute(Qt.WA_TranslucentBackground)

        # Use QVBoxLayout for relative positioning
        layout = QVBoxLayout(self)
        layout.addWidget(self.length_text)

    def mousePressEvent(self, event):
        if self._panning_wanted(event):
            self._pan = (event.position().x(), self.pan_hooks[0]())
            self.setCursor(Qt.ClosedHandCursor)
            return
        self.store_new_rectangle(event)

    def mouseMoveEvent(self, event):
        if self._pan is not None:
            start_x, start_offset = self._pan
            dragged = (start_x - event.position().x()) * self.pan_hooks[1]()
            self.pan_hooks[2](start_offset + dragged)
            return
        if not event.buttons():  # hovering: [Shift] announces that the panel can be dragged
            self.show_pan_cursor(bool(event.modifiers() & Qt.ShiftModifier))
            return
        self.update_last_rectangle(event)
        self.update()

    def mouseReleaseEvent(self, event):
        if self._pan is not None:
            self._pan = None
            self.pan_hooks[3]()
            self.show_pan_cursor(bool(event.modifiers() & Qt.ShiftModifier))
            return
        self.update_last_rectangle(event)
        self.changesMade.emit()
        self.update_text_label()
        self.update()

    def show_pan_cursor(self, shown):
        """Open hand while [Shift] is held (the key filter also calls this), closed hand
        while dragging, normal cursor otherwise."""
        if self._pan is not None:
            return
        if shown and self.pan_hooks is not None:
            self.setCursor(Qt.OpenHandCursor)
        else:
            self.unsetCursor()

    def _panning_wanted(self, event):
        return (
            self.pan_hooks is not None
            and event.button() == Qt.LeftButton
            and bool(event.modifiers() & Qt.ShiftModifier)
        )

    def paintEvent(self, event):
        qp = QPainter(self)
        qp.setBrush(self.brush)
        for corners in self.stored_corners:
            width = corners[1].x() - corners[0].x()
            height = corners[1].y() - corners[0].y()
            qp.drawRect(QRect(corners[0].x(), corners[0].y(), width, height))
            # for line, width, height in zip(self.stored_corners, self.width, self.height):

    def resizeEvent(self, event):
        self.rect_limits = self.rect()

    def store_new_rectangle(self, event):
        self.stored_corners.append([event.pos(), event.pos()])
        # self.width.append([])
        # self.height.append([])

    def update_last_rectangle(self, event):
        self.stored_corners[-1][1] = event.pos()
        self.respect_boder()

    def respect_boder(self):
        if self.stored_corners[-1][1].y() < self.rect_limits.top():
            self.stored_corners[-1][1].setY(self.rect_limits.top())

    def update_text_label(self):
        total_length = sum(
            [abs(corners[1].x() - corners[0].x()) for corners in self.stored_corners]
        )
        # self.length_text.setText(f"Total Length: {round(total_length, 2)} s")

    def reset(self):
        self.stored_corners = []
        self.changesMade.emit()
        self.update()

        # self.width          = []
        # self.height         = []
