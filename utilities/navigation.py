"""Where the signal panel looks: the displayed epoch and the view offset.

This module is the only writer of the displayed epoch (`ui.this_epoch` is a read-only
property over it) and of the view offset: how far the panel is scrolled away from the
epoch-aligned window, in seconds (see GLOSSARY: View offset). Every rule about where the
view may go lives here, once:

* the epoch is always clamped to the recording,
* the offset never grows past one epoch length and never past the recording's ends;
  `rebase` folds whole epochs into the displayed epoch without moving the signal,
* jumping to another epoch snaps the view back onto the epoch grid,
* arrow keys snap a scrolled view back before they navigate.

It is also the only trigger of a repaint. Requests are coalesced: the cheap panels are
painted once per event-loop drain (so key presses arriving faster than a paint collapse
into one), the expensive ones once navigation has stood still for SETTLE_MS. `flush`
paints what is still pending right now, for tests, screenshots and video scenes.
"""

from signal_processing.times_vector import epoch_window
from utilities import display

EPOCH = "epoch"
SETTINGS = "settings"

SCROLL_STEP_S = 1.0  # Shift+Arrow step


class Navigation:
    SETTLE_MS = 120

    def __init__(self, ui):
        self._ui = ui
        self._epoch = 0
        self._offset = 0.0
        self._full_signal = False
        self._parts = set()
        self._light = None
        self._heavy = None

    # -- reads ------------------------------------------------------------------
    @property
    def epoch(self):
        return self._epoch

    @property
    def offset(self):
        return self._offset

    def view_window(self):
        """(times, indices, border) the signal panel currently shows."""
        return epoch_window(self._ui.times, self._epoch, self._offset)

    def visible_span(self):
        """(first, last) second the signal panel currently shows."""
        times = self.view_window()[0]
        return times[0], times[-1]

    def middle_epoch(self):
        """Epoch in the middle of the panel: the one the epoch counter, the stage badge
        and the epoch indicator lines describe while scrolling."""
        epoch = self._epoch + int(round(self._offset / self._epoch_length()))
        return self._clamp(epoch)

    # -- writes -----------------------------------------------------------------
    def goto(self, epoch):
        """Show `epoch` (clamped to the recording), back on the epoch grid. True when the
        view moved."""
        epoch = self._clamp(int(epoch))
        if epoch == self._epoch and not self._offset:
            return False
        self._epoch = epoch
        self._set_offset(0.0)
        self.paint()
        return True

    def scroll(self, seconds):
        """Scroll the panel `seconds` away from the epoch window (clamped to one epoch
        and to the recording's ends). True when the view moved."""
        epoch_length = self._epoch_length()
        seconds = max(-epoch_length, min(float(seconds), epoch_length))
        seconds = max(-self._epoch * epoch_length,
                      min(seconds, (self._last() - self._epoch) * epoch_length))
        if seconds == self._offset:
            return False
        self._offset = seconds
        self.paint()
        return True

    def nudge(self, seconds):
        """Shift+Arrow: move the view by `seconds` and keep the slider around its middle."""
        if self.scroll(self._offset + seconds):
            self.rebase()
            self._show_offset()
            return True
        return False

    def rebase(self):
        """Fold whole epochs of the offset into the displayed epoch. The signal keeps its
        position, but the epoch the panel belongs to changes: its centre line, its shaded
        extension and the epoch labels are repainted, and the slider handle comes back
        towards its middle."""
        epoch_length = self._epoch_length()
        steps = int(round(self._offset / epoch_length))
        steps = max(-self._epoch, min(steps, self._last() - self._epoch))
        if steps:
            self._epoch += steps
            self._offset -= steps * epoch_length
            self.paint()

    def snap(self):
        """Back onto the epoch grid: the epoch in the middle of the view becomes the
        displayed epoch. True when the view was scrolled (and the caller's key is used
        up)."""
        if not self._offset:
            return False
        self._epoch = self.middle_epoch()
        self._set_offset(0.0)
        self.paint()
        return True

    def arrow_key(self, direction, shift):
        """Left/Right (direction -1/+1), with or without Shift. The one place the arrow
        keys are interpreted."""
        if shift:
            self.nudge(direction * SCROLL_STEP_S)
        elif not self.snap():
            # A scrolled view snaps back onto the epoch grid first
            self.goto(self._epoch + direction)

    def reset(self):
        """New recording: first epoch, no scrolling, slider in the middle and scaled to
        the epoch length (which the configuration only knows once the recording is read)."""
        self._epoch = 0
        self._offset = 0.0
        self._full_signal = False
        self._parts = set()
        slider = getattr(self._ui, "NavigationSlider", None)
        if slider is None:
            return
        config = getattr(self._ui, "config", None)
        if config is not None:
            slider.set_epoch_length(config[0]["Epoch_length_s"])
        slider.show_offset(0.0)

    # -- painting ---------------------------------------------------------------
    def paint(self, scope=EPOCH, parts=()):
        """Repaint `scope` (EPOCH or SETTINGS, see utilities.display).

        EPOCH is coalesced: the cheap panels are painted once per event-loop drain, the
        expensive ones once the view stands still. SETTINGS paints at once: it follows a
        user action that already waited (filters, channel settings, the overlay), and its
        caller expects the panels to show the new settings when it returns."""
        if not self._panels_alive():
            return
        if scope == SETTINGS:
            self._full_signal = True
            self._parts |= set(parts)
            light, heavy = self._timers()
            light.stop()
            heavy.stop()
            self._paint_light()
            self._paint_heavy()
            return
        light, heavy = self._timers()
        light.start()
        # Restarted by every request: the expensive panels are computed once, for the
        # view navigation actually stops on.
        heavy.start(self.SETTLE_MS)

    def flush(self):
        """Paint everything still pending right now (tests, screenshots, video scenes)."""
        if not self._panels_alive():
            return
        light, heavy = self._timers()
        if light.isActive():
            light.stop()
            self._paint_light()
        if heavy.isActive():
            heavy.stop()
            self._paint_heavy()

    def _paint_light(self):
        if not self._panels_alive():
            return
        full_signal, parts = self._full_signal, self._parts
        self._full_signal, self._parts = False, set()
        display.paint_panels(self._ui, full_signal=full_signal, parts=parts,
                             epoch=self._epoch, middle_epoch=self.middle_epoch(),
                             offset_s=self._offset, span=self.visible_span())

    def _paint_heavy(self):
        if not self._panels_alive():
            return
        display.paint_heavy(self._ui, epoch=self._epoch, offset_s=self._offset)

    def _panels_alive(self):
        """False before the panels exist (startup, headless stubs) and after the window
        was closed: a pending timer must not paint on deleted C++ objects."""
        from shiboken6 import isValid

        panel = getattr(self._ui, "SignalWidget", None)
        return panel is not None and isValid(panel)

    def _timers(self):
        """The coalescing timers, made on first use. They are parented to the panel they
        repaint: when the recording's widgets go away, pending timers go with them
        instead of firing on deleted C++ objects."""
        if self._light is None:
            panel = getattr(self._ui, "SignalWidget", None)
            if panel is None:
                return None, None
            from PySide6.QtCore import QTimer

            self._light = QTimer(panel)
            self._light.setSingleShot(True)
            self._light.setInterval(0)
            self._light.timeout.connect(self._paint_light)
            self._heavy = QTimer(panel)
            self._heavy.setSingleShot(True)
            self._heavy.timeout.connect(self._paint_heavy)
        return self._light, self._heavy

    # -- helpers ----------------------------------------------------------------
    def _epoch_length(self):
        return self._ui.config[0]["Epoch_length_s"]

    def _last(self):
        return max(0, getattr(self._ui, "numepo", 1) - 1)

    def _clamp(self, epoch):
        return max(0, min(epoch, self._last()))

    def _set_offset(self, seconds):
        self._offset = seconds
        self._show_offset()

    def _show_offset(self):
        slider = getattr(self._ui, "NavigationSlider", None)
        if slider is not None:
            slider.show_offset(self._offset)


def nav(ui):
    """The window's Navigation, made on first use."""
    navigation = getattr(ui, "navigation", None)
    if navigation is None:
        navigation = Navigation(ui)
        ui.navigation = navigation
    return navigation


def goto(ui, epoch):
    return nav(ui).goto(epoch)


def scroll(ui, seconds):
    return nav(ui).scroll(seconds)


def nudge(ui, seconds):
    return nav(ui).nudge(seconds)


def rebase(ui):
    nav(ui).rebase()


def snap(ui):
    return nav(ui).snap()


def arrow_key(ui, direction, shift=False):
    nav(ui).arrow_key(direction, shift)


def reset(ui):
    nav(ui).reset()


def paint(ui, scope=EPOCH, parts=()):
    nav(ui).paint(scope, parts)


def flush(ui):
    nav(ui).flush()


def offset(ui):
    return nav(ui).offset


def view_window(ui):
    return nav(ui).view_window()


def visible_span(ui):
    return nav(ui).visible_span()


def view_epoch(ui):
    return nav(ui).middle_epoch()
