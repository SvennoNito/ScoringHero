"""Continuous view offset: how far the signal panel is scrolled away from the
epoch-aligned window of `ui.this_epoch`, in seconds.

The navigation slider under the signal panel and Shift+Arrow move the offset; arrow
keys and stage keys snap back onto the epoch grid (offset 0) before they do anything
else. The offset never grows past one epoch length: `rebase` folds whole epochs into
`ui.this_epoch` without moving the view, so the slider handle returns to the middle.
"""

from signal_processing.times_vector import epoch_window


def offset(ui):
    """Seconds the panel is scrolled away from the epoch window; 0 on the grid."""
    return getattr(ui, "view_offset_s", 0.0)


def view_window(ui):
    """(times, indices, border) the signal panel currently shows."""
    return epoch_window(ui.times, ui.this_epoch, offset(ui))


def visible_span(ui):
    """(first, last) second the signal panel currently shows."""
    times = view_window(ui)[0]
    return times[0], times[-1]


def view_epoch(ui):
    """Epoch in the middle of the panel: the one the epoch counter, the stage badge and
    the epoch indicator lines describe while scrolling."""
    epolen = ui.config[0]["Epoch_length_s"]
    epoch = ui.this_epoch + int(round(offset(ui) / epolen))
    return max(0, min(epoch, ui.numepo - 1))


def set_offset(ui, seconds):
    """Scroll the panel `seconds` away from the epoch window (clamped to one epoch and
    to the recording's ends) and schedule the redraw. True when the view moved."""
    epolen = ui.config[0]["Epoch_length_s"]
    seconds = max(-epolen, min(float(seconds), epolen))
    seconds = max(-ui.this_epoch * epolen,
                  min(seconds, (ui.numepo - 1 - ui.this_epoch) * epolen))
    if seconds == offset(ui):
        return False
    ui.view_offset_s = seconds
    _redraw(ui)
    return True


def nudge(ui, seconds):
    """Shift+Arrow: move the view by `seconds` and keep the slider around its middle."""
    if set_offset(ui, offset(ui) + seconds):
        rebase(ui)
        ui.NavigationSlider.show_offset(offset(ui))
        return True
    return False


def rebase(ui):
    """Fold whole epochs of the offset into `ui.this_epoch`. The signal keeps its
    position, but the epoch the panel belongs to changes: its centre line, its shaded
    extension and the epoch labels are repainted, and the slider handle comes back
    towards its middle."""
    epolen = ui.config[0]["Epoch_length_s"]
    steps = int(round(offset(ui) / epolen))
    steps = max(-ui.this_epoch, min(steps, ui.numepo - 1 - ui.this_epoch))
    if steps:
        ui.this_epoch += steps
        ui.view_offset_s = offset(ui) - steps * epolen
        _redraw(ui)


def snap(ui):
    """Back onto the epoch grid: the epoch in the middle of the view becomes the
    displayed epoch. True when the view was scrolled (and the caller's key is used up)."""
    if not offset(ui):
        return False
    ui.this_epoch = view_epoch(ui)
    ui.view_offset_s = 0.0
    ui.NavigationSlider.show_offset(0.0)
    _redraw(ui)
    return True


def reset(ui):
    """New recording: no scrolling, slider in the middle and scaled to the epoch length
    (which the configuration only knows once the recording is read)."""
    ui.view_offset_s = 0.0
    slider = getattr(ui, "NavigationSlider", None)
    if slider is None:
        return
    config = getattr(ui, "config", None)
    if config is not None:
        slider.set_epoch_length(config[0]["Epoch_length_s"])
    slider.show_offset(0.0)


def _redraw(ui):
    from utilities.epoch_navigator import request_redraw

    request_redraw(ui)
