"""The panel row spans must fit in the grid and never overlap."""

from ui.layout import (
    GRID_ROWS,
    NAVIGATION_SLIDER_ROW,
    NAVIGATION_SLIDER_ROWSPAN,
    SIGNAL_PANEL_ROW,
    SIGNAL_PANEL_ROWSPAN_TF_HIDDEN,
    SIGNAL_PANEL_ROWSPAN_TF_VISIBLE,
    TF_PANEL_ROW,
    TF_PANEL_ROWSPAN,
)


def test_signal_panel_stops_before_the_navigation_slider_when_tf_visible():
    assert SIGNAL_PANEL_ROW + SIGNAL_PANEL_ROWSPAN_TF_VISIBLE <= NAVIGATION_SLIDER_ROW
    assert NAVIGATION_SLIDER_ROW + NAVIGATION_SLIDER_ROWSPAN <= TF_PANEL_ROW
    assert TF_PANEL_ROW + TF_PANEL_ROWSPAN <= GRID_ROWS


def test_signal_panel_fills_the_grid_when_tf_hidden():
    assert SIGNAL_PANEL_ROW + SIGNAL_PANEL_ROWSPAN_TF_HIDDEN == GRID_ROWS
