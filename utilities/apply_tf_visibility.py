from screenshot.screenshot_dialog import update_panel_actions
from ui.layout import (
    GRID_COLUMNS,
    SIGNAL_PANEL_ROW,
    SIGNAL_PANEL_ROWSPAN_TF_HIDDEN,
    SIGNAL_PANEL_ROWSPAN_TF_VISIBLE,
)


def apply_tf_visibility(ui):
    """Show or hide the TF panel and resize the EEG signal panel accordingly.

    Row spans come from ui/layout.py: the signal panel shrinks when the
    time-frequency panel is visible and expands over the whole grid when it
    is hidden.
    """
    visible = ui.config[0].get("Wavelet_panel_visible", True)
    rowspan = SIGNAL_PANEL_ROWSPAN_TF_VISIBLE if visible else SIGNAL_PANEL_ROWSPAN_TF_HIDDEN
    if visible:
        ui.TFWidget.graphics.show()
    else:
        ui.TFWidget.graphics.hide()
    ui.central_layout.addWidget(ui.SignalWidget.axes, SIGNAL_PANEL_ROW, 0, rowspan, GRID_COLUMNS)
    ui.central_layout.addWidget(ui.PaintEventWidget, SIGNAL_PANEL_ROW, 0, rowspan, GRID_COLUMNS)
    ui.SignalWidget.axes.getAxis("bottom").setStyle(showValues=not visible)
    update_panel_actions(ui)
