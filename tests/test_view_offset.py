"""Continuous scrolling: the view offset, the epoch it reports, and snapping."""

import numpy as np
import pytest

from signal_processing.times_vector import epoch_window, turn_into_epochs
from utilities import view_offset


class _Slider:
    def __init__(self):
        self.offset = 0.0

    def show_offset(self, offset_s):
        self.offset = offset_s

    def set_epoch_length(self, epoch_length_s):
        self.epoch_length_s = epoch_length_s


class _UI:
    """Just enough of the main window for the offset functions."""

    def __init__(self, numepo=10, epoch_length_s=30, srate=100):
        self.numepo = numepo
        self.this_epoch = 5
        self.config = ({"Epoch_length_s": epoch_length_s}, [])
        self.times = turn_into_epochs(numepo * epoch_length_s * srate, epoch_length_s, srate, 0, 0)
        self.NavigationSlider = _Slider()
        self.redraws = 0


@pytest.fixture
def ui(monkeypatch):
    ui = _UI()
    monkeypatch.setattr(view_offset, "_redraw", lambda u: setattr(u, "redraws", u.redraws + 1))
    return ui


def test_offset_moves_the_window_by_whole_samples(ui):
    view_offset.set_offset(ui, 2.5)
    times = view_offset.view_window(ui)[0]
    assert times[0] == pytest.approx(5 * 30 + 2.5)
    assert view_offset.visible_span(ui)[0] == pytest.approx(5 * 30 + 2.5)


def test_offset_is_clamped_to_one_epoch_and_to_the_recording(ui):
    view_offset.set_offset(ui, 120)
    assert view_offset.offset(ui) == 30
    ui.this_epoch, ui.view_offset_s = 0, 0.0
    view_offset.set_offset(ui, -10)
    assert view_offset.offset(ui) == 0


def test_view_epoch_follows_the_middle_of_the_panel(ui):
    view_offset.set_offset(ui, 14)
    assert view_offset.view_epoch(ui) == 5
    view_offset.set_offset(ui, 16)
    assert view_offset.view_epoch(ui) == 6


def test_rebase_keeps_the_view_and_recentres_the_slider(ui):
    view_offset.set_offset(ui, 25)
    before = view_offset.view_window(ui)[0]
    view_offset.rebase(ui)
    assert ui.this_epoch == 6 and view_offset.offset(ui) == pytest.approx(-5)
    assert np.array_equal(view_offset.view_window(ui)[0], before)


def test_snap_moves_to_the_epoch_in_the_middle_and_reports_the_key_as_used(ui):
    view_offset.set_offset(ui, 20)
    assert view_offset.snap(ui) is True
    assert ui.this_epoch == 6 and view_offset.offset(ui) == 0
    assert ui.NavigationSlider.offset == 0
    assert view_offset.snap(ui) is False  # already on the grid: the key does something else


def test_window_without_offset_is_the_epoch_window(ui):
    plain = ui.times[5]
    shifted = epoch_window(ui.times, 5, 0.0)
    assert np.array_equal(plain[1], shifted[1]) and plain[2] == shifted[2]


def test_window_keeps_its_width_at_the_recording_end(ui):
    """Scrolling past the last sample stops; the panel must not shrink."""
    width = len(ui.times[ui.numepo - 1][1])
    ui.this_epoch = ui.numepo - 1
    view_offset.set_offset(ui, 30)
    assert len(view_offset.view_window(ui)[1]) == width
    ui.this_epoch, ui.view_offset_s = 0, 0.0
    view_offset.set_offset(ui, -30)
    assert len(view_offset.view_window(ui)[1]) == len(ui.times[0][1])
