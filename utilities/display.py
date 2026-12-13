"""Painting the panels: the one place that decides what a repaint covers.

Callers never call this module; they ask `utilities.navigation` for a repaint, which
coalesces the requests and calls in here. Two scopes:

EPOCH
    The displayed epoch or the view offset moved. The signal panel is updated in place,
    the drawn rectangles and their measurements are cleared, and the epoch indicator
    lines follow the epoch in the middle of the panel.

SETTINGS
    Channel settings, filters, the overlay or a channel name changed. The signal panel is
    rebuilt from scratch, the panels of the recomputed analysis parts are redrawn, and
    the drawn rectangles stay where they are.

Both scopes end in the expensive panels (epoch periodogram, time-frequency), which
navigation defers until navigation stands still.
"""

from signal_processing.compute_epoch_periodogram import compute_epoch_periodogram
from utilities.epoch_status import status_bar_state
from utilities.hypnogram_data import hypnogram_data
from utilities.overlay_state import get_overlay_signal_for_display
from utilities.tf_config_helper import call_tf_widget


def paint_panels(ui, *, full_signal, parts, epoch, middle_epoch, offset_s, span):
    """The cheap panels. `full_signal` rebuilds the signal panel instead of updating it
    in place; `parts` names the analysis parts whose panels were recomputed."""
    if "spectrogram" in parts:
        ui.SpectogramWidget.draw_spectogram(ui.power, ui.freqs, ui.freqsOI, ui.config,
                                            getattr(ui, "slope", None),
                                            getattr(ui, "slope_baseline", None))
        ui.HypnogramWidget.draw_hypnogram(hypnogram_data(ui))  # the SWA trace comes from the spectrogram

    overlay = get_overlay_signal_for_display(ui)
    if full_signal:
        ui.SignalWidget.draw_signal(ui.config, ui.eeg_data_display, ui.times, epoch,
                                    overlay, offset_s)
    else:
        ui.SignalWidget.update_signal(ui.config, ui.eeg_data_display, ui.times, epoch,
                                      overlay, offset_s)
        # The green rectangles and their measurements belong to the epoch left behind
        ui.PaintEventWidget.reset()
        ui.SignalWidget.text_amplitude_box.setText("")
        ui.SignalWidget.text_amplitude_signal.setText("")
        ui.SignalWidget.text_period.setText("")

    ui.StatusReadout.update(status_bar_state(ui))
    ui.SpectogramWidget.update_epoch_indicator(middle_epoch)
    ui.HypnogramWidget.update_epoch_indicator(middle_epoch)
    ui.SignalWidget.draw_events(ui.events, span)
    # Imported here: the sleep report pulls in reportlab, matplotlib and PIL, which
    # every start-up and every headless test would otherwise pay for.
    from export.export_sleep_report import update_export_menu_state
    update_export_menu_state(ui)


def paint_heavy(ui, *, epoch, offset_s):
    """The panels whose recomputation dominates an epoch change."""
    freqs, power, channel_name = compute_epoch_periodogram(ui, epoch)
    ui.RectanglePower.update_powerline(freqs, power, channel_name)
    call_tf_widget(ui, epoch, offset_s)


