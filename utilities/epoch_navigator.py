from PySide6.QtCore import QObject, QTimer

from .refresh_gui import refresh_heavy, refresh_light


class EpochNavigator(QObject):
    """Coalesces rapid epoch changes (arrow keys, key auto-repeat).

    A request moves ui.this_epoch at once but paints nothing inline: the cheap
    panels (signal, status, epoch indicators, events) are repainted once per
    event-loop drain, so key presses arriving faster than a redraw collapse
    into a single paint, and the expensive panels (Morlet TF, periodogram) are
    recomputed only once navigation stands still for SETTLE_MS.
    """

    SETTLE_MS = 120

    def __init__(self, ui):
        # Parented to the panel it repaints: when the recording's widgets go away, the
        # pending timers go with them instead of firing on deleted C++ objects.
        super().__init__(ui.SignalWidget)
        self._ui = ui
        self._light = QTimer(self)
        self._light.setSingleShot(True)
        self._light.setInterval(0)
        self._light.timeout.connect(self._paint_light)
        self._heavy = QTimer(self)
        self._heavy.setSingleShot(True)
        self._heavy.timeout.connect(self._paint_heavy)

    def schedule(self):
        """Repaint the panels for the current view: the cheap ones at the next event
        loop drain, the expensive ones once the view stands still."""
        self._light.start()
        # Restarted by every request: the expensive panels are computed once, for the
        # epoch navigation actually stops on.
        self._heavy.start(self.SETTLE_MS)

    def goto(self, epoch):
        """Show `epoch` (clamped to the recording), scheduling the redraws."""
        epoch = max(0, min(int(epoch), self._ui.numepo - 1))
        if epoch == self._ui.this_epoch:
            return
        self._ui.this_epoch = epoch
        self.schedule()

    def flush(self):
        """Paint everything still pending right now (tests, screenshots, video scenes)."""
        if self._light.isActive():
            self._light.stop()
            self._paint_light()
        if self._heavy.isActive():
            self._heavy.stop()
            self._paint_heavy()

    def _paint_light(self):
        refresh_light(self._ui)

    def _paint_heavy(self):
        refresh_heavy(self._ui)


def _navigator(ui):
    """The ui's coalescing navigator, made on first use."""
    navigator = getattr(ui, "epoch_navigator", None)
    if navigator is None:
        navigator = EpochNavigator(ui)
        ui.epoch_navigator = navigator
    return navigator


def navigate_to(ui, epoch):
    """Move to `epoch` through the ui's (lazily created) coalescing navigator."""
    _navigator(ui).goto(epoch)


def request_redraw(ui):
    """Repaint for a view change that is not an epoch change (continuous scrolling)."""
    _navigator(ui).schedule()
