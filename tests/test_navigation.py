"""Continuous scrolling: the view offset, the epoch it reports, and snapping.

Pure: a stub window without panels, so nothing paints (see utilities.navigation)."""

import numpy as np
import pytest

from signal_processing.times_vector import epoch_window, turn_into_epochs
from utilities.navigation import Navigation


class _Bar:
    def __init__(self):
        self.position = 0.0
        self.span = (0.0, 0.0)

    def show_position(self, start_s):
        self.position = start_s

    def set_span(self, recording_s, window_s):
        self.span = (recording_s, window_s)


class _UI:
    """Just enough of the main window for navigation."""

    def __init__(self, numepo=10, epoch_length_s=30, srate=100):
        self.numepo = numepo
        self.config = ({"Epoch_length_s": epoch_length_s}, [])
        self.times = turn_into_epochs(numepo * epoch_length_s * srate, epoch_length_s, srate, 0, 0)
        self.NavigationBar = _Bar()
        self.navigation = Navigation(self)
        self.navigation.goto(5)

    @property
    def this_epoch(self):
        return self.navigation.epoch


@pytest.fixture
def nav():
    return _UI().navigation


def test_offset_moves_the_window_by_whole_samples(nav):
    nav.scroll(2.5)
    assert nav.view_window()[0][0] == pytest.approx(5 * 30 + 2.5)
    assert nav.visible_span()[0] == pytest.approx(5 * 30 + 2.5)


def test_offset_is_clamped_to_one_epoch_and_to_the_recording(nav):
    nav.scroll(120)
    assert nav.offset == 30
    nav.goto(0)
    nav.scroll(-10)
    assert nav.offset == 0


def test_view_epoch_follows_the_middle_of_the_panel(nav):
    nav.scroll(14)
    assert nav.middle_epoch() == 5
    nav.scroll(16)
    assert nav.middle_epoch() == 6


def test_rebase_keeps_the_view_and_recentres_the_slider(nav):
    nav.scroll(25)
    before = nav.view_window()[0]
    nav.rebase()
    assert nav.epoch == 6 and nav.offset == pytest.approx(-5)
    assert np.array_equal(nav.view_window()[0], before)


def test_snap_moves_to_the_epoch_in_the_middle_and_reports_the_key_as_used(nav):
    nav.scroll(20)
    assert nav.snap() is True
    assert nav.epoch == 6 and nav.offset == 0
    assert nav._ui.NavigationBar.position == pytest.approx(6 * 30)
    assert nav.snap() is False  # already on the grid: the key does something else


def test_the_navigation_bar_positions_the_view_anywhere_in_the_recording(nav):
    assert nav.go_to_time(74.5) is True
    assert nav.epoch == 2 and nav.offset == pytest.approx(14.5)
    assert nav.visible_span()[0] == pytest.approx(74.5)
    assert nav.go_to_time(74.5) is False  # already there
    nav.go_to_time(10 ** 6)  # past the end: the last epoch, not beyond it
    assert nav.epoch == nav._ui.numepo - 1 and nav.offset == 0
    nav.go_to_time(-5)
    assert nav.epoch == 0 and nav.offset == 0


def test_the_navigation_bar_shows_the_window_in_the_whole_recording(nav):
    nav.scroll(12)
    bar = nav._ui.NavigationBar
    assert bar.position == pytest.approx(5 * 30 + 12)
    assert bar.span[0] == pytest.approx(10 * 30)  # whole recording
    assert bar.span[1] == pytest.approx(30, abs=0.5)  # handle: the displayed window


def test_goto_clamps_to_the_recording_and_leaves_the_grid_alone(nav):
    nav.scroll(10)
    assert nav.goto(99) is True
    assert nav.epoch == nav._ui.numepo - 1 and nav.offset == 0
    assert nav.goto(-5) is True and nav.epoch == 0
    assert nav.goto(0) is False  # already there, on the grid


def test_arrow_key_snaps_a_scrolled_view_before_it_navigates(nav):
    nav.scroll(20)
    nav.arrow_key(1, shift=False)
    assert nav.epoch == 6 and nav.offset == 0  # the key was used up by the snap
    nav.arrow_key(1, shift=False)
    assert nav.epoch == 7


def test_window_without_offset_is_the_epoch_window(nav):
    plain = nav._ui.times[5]
    shifted = epoch_window(nav._ui.times, 5, 0.0)
    assert np.array_equal(plain[1], shifted[1]) and plain[2] == shifted[2]


def test_window_keeps_its_width_at_the_recording_end(nav):
    """Scrolling past the last sample stops; the panel must not shrink."""
    times = nav._ui.times
    width = len(times[nav._ui.numepo - 1][1])
    nav.goto(nav._ui.numepo - 1)
    nav.scroll(30)
    assert len(nav.view_window()[1]) == width
    nav.goto(0)
    nav.scroll(-30)
    assert len(nav.view_window()[1]) == len(times[0][1])
