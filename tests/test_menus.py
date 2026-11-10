"""Menu bar structure and enabled state, observed through the booted app."""

from PySide6.QtGui import QKeySequence

MENU_ORDER = [
    "File", "Stages", "Events", "Autoscore", "Detectors", "Filter",
    "Utilities", "Compare", "Configuration", "Help",
]


def _menus(ui):
    return {a.text(): a.menu() for a in ui.menu.actions()}


def _items(menu):
    return [a.text() for a in menu.actions() if not a.isSeparator()]


def test_menu_bar_order(loaded_ui):
    assert [a.text() for a in loaded_ui.menu.actions()] == MENU_ORDER


def test_detectors_filter_and_utilities_contents(loaded_ui):
    menus = _menus(loaded_ui)
    assert _items(menus["Detectors"]) == [
        "K-Complex Detection (MT-KCD)",
        "Spindle Detection (MT-Spindle)",
    ]
    assert _items(menus["Filter"]) == ["Open filter settings"]
    assert _items(menus["Utilities"]) == ["Zoom on selected EEG", "Screenshot"]


def test_detectors_and_filter_menus_wait_for_a_recording(unloaded_ui, loaded_ui):
    before = _menus(unloaded_ui)
    after = _menus(loaded_ui)
    for name in ("Detectors", "Filter", "Utilities"):
        assert not before[name].isEnabled(), name
        assert after[name].isEnabled(), name


def test_ctrl_f_opens_filter_settings(loaded_ui):
    action = _menus(loaded_ui)["Filter"].actions()[0]
    assert action.shortcut() == QKeySequence("Ctrl+F")
    action.trigger()
    assert loaded_ui.FilterWindow.isVisible()
    loaded_ui.FilterWindow.close()


def test_file_menu_has_load_signal_submenu_with_physio_action(loaded_ui):
    file_menu = _menus(loaded_ui)["File"]
    load_signal = {a.text(): a.menu() for a in file_menu.actions() if a.menu()}["Load signal"]
    assert "Load physiological signal (.tsv.gz)" in _items(load_signal)
    assert loaded_ui.action_load_physio.objectName() == "action_load_physio"


def test_file_menu_has_add_signal_action(loaded_ui):
    file_menu = _menus(loaded_ui)["File"]
    assert "Add signal..." in _items(file_menu)
    assert loaded_ui.action_add_signal.objectName() == "action_add_signal"


def test_add_signal_action_waits_for_a_recording(unloaded_ui, loaded_ui):
    assert not unloaded_ui.action_add_signal.isEnabled()
    assert loaded_ui.action_add_signal.isEnabled()
