from signal_processing.compute_epoch_periodogram import compute_epoch_periodogram
from utilities.tf_config_helper import call_tf_widget
from utilities.overlay_state import get_overlay_signal_for_display
from utilities.view_offset import offset, visible_span


def redraw_parts(ui, parts):
    """Redraw after a settings change: the panels of the analysis parts in `parts`
    (the ones that were recomputed or restored), plus the always-cheap redraw_gui.
    Panels whose data did not change are left alone instead of being rebuilt."""
    if "spectrogram" in parts:
        ui.SpectogramWidget.draw_spectogram(ui.power, ui.freqs, ui.freqsOI, ui.config)
        ui.HypnogramWidget.draw_hypnogram(ui)  # the SWA trace comes from the spectrogram
        ui.SpectogramWidget.update_epoch_indicator(ui.this_epoch)
        ui.HypnogramWidget.update_epoch_indicator(ui.this_epoch)
    if "epoch_periodograms" in parts:
        freqs, power, channel_name = compute_epoch_periodogram(ui, ui.this_epoch)
        ui.RectanglePower.update_powerline(freqs, power, channel_name)
    redraw_gui(ui)


def redraw_gui(ui):
    # Redraw EEG data
    ui.SignalWidget.draw_signal(ui.config, ui.eeg_data_display, ui.times, ui.this_epoch,
                                 get_overlay_signal_for_display(ui), offset(ui))

    # Update display text
    ui.StatusReadout.update(ui)

    # Draw time-frequency panel
    call_tf_widget(ui)

    # Draw annotations
    ui.SignalWidget.draw_events(ui.events, visible_span(ui))
