"""Single source of truth for the main-window panel grid geometry.

The central layout is a 95-row x 101-column grid. Rows 0-9 hold the top
panels; rows 10-94 hold the signal panel, the navigation slider and the
time-frequency panel.
"""

GRID_ROWS = 95
GRID_COLUMNS = 101

# Signal panel (EEG traces) starts just below the top panels.
SIGNAL_PANEL_ROW = 10

# Time-frequency panel visible: signal panel shrinks to leave room for it.
SIGNAL_PANEL_ROWSPAN_TF_VISIBLE = 67
# Time-frequency panel hidden: signal panel takes the whole remaining grid.
SIGNAL_PANEL_ROWSPAN_TF_HIDDEN = 85

# Navigation slider sits directly under the signal panel (TF panel visible).
NAVIGATION_SLIDER_ROW = SIGNAL_PANEL_ROW + SIGNAL_PANEL_ROWSPAN_TF_VISIBLE
NAVIGATION_SLIDER_ROWSPAN = 2

TF_PANEL_ROW = NAVIGATION_SLIDER_ROW + NAVIGATION_SLIDER_ROWSPAN
TF_PANEL_ROWSPAN = GRID_ROWS - TF_PANEL_ROW
