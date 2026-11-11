"""Event regions on the signal panel across epoch navigation (see GLOSSARY: Event, Event
slot). Seam: `ui.SignalWidget.event_boxes`, the pyqtgraph region items drawn for the
displayed epoch's events."""

from scoring_model.events import N_SLOTS
from utilities.refresh_gui import refresh_gui


def _clear_all_events(ui):
    for slot in range(N_SLOTS):
        ui.edit_events(lambda events, slot=slot: events.clear(slot))


def _goto(ui, epoch):
    ui.this_epoch = epoch
    refresh_gui(ui)


def _visible_regions(ui):
    """(colour, (start, end)) of every currently visible event box, sorted. A box must
    also actually be attached to the signal panel's scene: draw_signal's axes.clear()
    detaches every item, and a reused-but-never-re-added box stays "visible" by its own
    flag while rendering nothing."""
    return sorted(
        (tuple(box.brush.color().getRgb()), tuple(box.getRegion()))
        for box in ui.SignalWidget.event_boxes
        if box.isVisible() and box.scene() is not None
    )


def _expected_regions(ui, epoch):
    return sorted(
        (ui.events.colour(slot), (float(start), float(end)))
        for slot, start, end in ui.events.events_in_epoch(epoch)
    )


def test_epoch_with_no_events_shows_no_regions(loaded_ui):
    ui = loaded_ui
    _clear_all_events(ui)
    _goto(ui, 0)
    assert _visible_regions(ui) == []


def test_epoch_with_one_event_shows_exactly_that_region(loaded_ui):
    ui = loaded_ui
    _clear_all_events(ui)
    length = ui.config[0]["Epoch_length_s"]
    ui.edit_events(lambda events: events.add(3, [(length + 5, length + 10)]))
    _goto(ui, 1)
    assert _visible_regions(ui) == _expected_regions(ui, 1) == [((255, 255, 102, 100), (length + 5, length + 10))]


def test_epoch_with_several_events_shows_all_matching_regions(loaded_ui):
    ui = loaded_ui
    _clear_all_events(ui)
    length = ui.config[0]["Epoch_length_s"]
    ui.edit_events(lambda events: events.add(2, [(2 * length, 2 * length + 10)]))
    ui.edit_events(lambda events: events.add(5, [(2 * length + 15, 2 * length + 20)]))
    ui.edit_events(lambda events: events.add(7, [(2 * length + 1, 2 * length + 3)]))
    _goto(ui, 2)
    regions = _visible_regions(ui)
    assert len(regions) == 3
    assert regions == _expected_regions(ui, 2)


def test_navigating_back_and_forth_updates_regions_without_leftovers(loaded_ui):
    ui = loaded_ui
    _clear_all_events(ui)
    length = ui.config[0]["Epoch_length_s"]
    ui.edit_events(lambda events: events.add(1, [(0, 5)]))
    ui.edit_events(lambda events: events.add(2, [(0, 5)]))
    ui.edit_events(lambda events: events.add(4, [(0, 5)]))
    ui.edit_events(lambda events: events.add(6, [(length, length + 3)]))

    _goto(ui, 0)
    assert _visible_regions(ui) == _expected_regions(ui, 0)
    assert len(_visible_regions(ui)) == 3

    _goto(ui, 1)
    assert _visible_regions(ui) == _expected_regions(ui, 1)
    assert len(_visible_regions(ui)) == 1

    _goto(ui, 0)
    assert _visible_regions(ui) == _expected_regions(ui, 0)
    assert len(_visible_regions(ui)) == 3


def test_redraw_gui_keeps_regions_visible(loaded_ui):
    """redraw_gui's draw_signal clears and rebuilds the signal panel's items (unlike
    plain navigation's update_signal): a previously-created, reused event box must not
    be silently left detached from the scene when that happens."""
    from utilities.redraw_gui import redraw_gui

    ui = loaded_ui
    _clear_all_events(ui)
    ui.edit_events(lambda events: events.add(3, [(5, 10)]))
    _goto(ui, 0)
    assert _visible_regions(ui) == _expected_regions(ui, 0) == [((255, 255, 102, 100), (5.0, 10.0))]

    redraw_gui(ui)
    assert _visible_regions(ui) == _expected_regions(ui, 0)
