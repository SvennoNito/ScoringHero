from signal_processing.compute_epoch_periodogram import compute_epoch_periodogram
from utilities.tf_config_helper import call_tf_widget
from utilities.overlay_state import get_overlay_signal_for_display
from utilities.view_offset import offset, view_epoch, visible_span


def refresh_gui(ui):
    """Full redraw of the epoch-dependent panels (cheap ones plus TF/periodogram)."""
    refresh_light(ui)
    refresh_heavy(ui)


def refresh_light(ui):
    """Panels cheap enough to repaint on every epoch change during fast navigation."""
    # Update EEG signal
    ui.SignalWidget.update_signal(ui.config, ui.eeg_data_display, ui.times, ui.this_epoch,
                                   get_overlay_signal_for_display(ui), offset(ui))

    # Update display text
    ui.StatusReadout.update(ui)

    # Update epoch indicator lines; while scrolling they follow the epoch in the middle
    # of the panel
    epoch = view_epoch(ui)
    ui.SpectogramWidget.update_epoch_indicator(epoch)
    ui.HypnogramWidget.update_epoch_indicator(epoch)

    # Remove green rectangles
    ui.PaintEventWidget.reset()

    # Remove rectangle size text
    ui.SignalWidget.text_amplitude_box.setText("")
    ui.SignalWidget.text_amplitude_signal.setText("")
    ui.SignalWidget.text_period.setText("")

    # Draw annotations
    ui.SignalWidget.draw_events(ui.events, visible_span(ui))

    # Update export menu state based on scoring
    _update_export_menu_state(ui)


def refresh_heavy(ui):
    """Panels whose recomputation dominates an epoch change; deferred while navigating."""
    # Show power line of epoch
    freqs, power, channel_name = compute_epoch_periodogram(ui, ui.this_epoch)
    ui.RectanglePower.update_powerline(freqs, power, channel_name)

    # Update time-frequency panel
    call_tf_widget(ui)


def _update_export_menu_state(ui):
    """Enable/disable sleep report export based on scoring availability."""
    has_scores = any(stage is not None for stage in ui.scoring.stages())
    if hasattr(ui, "action_export_sleep_report"):
        ui.action_export_sleep_report.setEnabled(has_scores)
