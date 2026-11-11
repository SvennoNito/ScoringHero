"""Headless app fixture: `loaded_ui` boots ScoringHero offscreen with a temp copy of
example_data/example_data.mat, so tests and smoke runs never touch tracked files.

Booting waits for the worker thread that builds the displayed signal and analysis data.
The first boot computes the spectrogram (~2 s) and writes the disk cache; a session
fixture does that once so every test boots from the warm cache (~0.2 s)."""

import json
import os
import shutil
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

EXAMPLE_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "example_data"
)
EXTENSIONS = (".mat", ".scoring.json", ".config.json", ".cache.pkl")


# Display toggles the tracked example config sets for the film; tests assume the defaults.
_FILM_DISPLAY_KEYS = ("Show_vertical_grid", "Show_zero_lines", "Show_amplitude_lines")


def _copy_example(source_dir, target_dir):
    for ext in EXTENSIONS:
        src = os.path.join(source_dir, "example_data" + ext)
        if os.path.exists(src):
            shutil.copy(src, target_dir)
    config_path = os.path.join(target_dir, "example_data.config.json")
    if os.path.exists(config_path):
        with open(config_path) as f:
            config = json.load(f)
        for key in _FILM_DISPLAY_KEYS:
            config[0].pop(key, None)
        with open(config_path, "w") as f:
            json.dump(config, f)


def wait_until_loaded(ui):
    """Wait for the worker thread that builds the displayed signal and analysis data, so
    no thread outlives the test and the hypnogram and spectrogram exist."""
    from PySide6 import QtWidgets

    app = QtWidgets.QApplication.instance()
    end = time.time() + 120
    while getattr(ui, "_busy_runners", None) and time.time() < end:
        app.processEvents()
        time.sleep(0.01)
    assert not getattr(ui, "_busy_runners", None), "recording did not finish loading"


def _build(directory):
    """Build the app window in `directory` without opening a recording; returns (app, window, ui)."""
    from PySide6 import QtWidgets

    import scoringhero as sh
    from style.appstyler import appstyler
    from style.apply_app_theme import apply_app_theme

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    ui = sh.Ui_MainWindow()
    window = sh.MyMainWindow(ui)
    sh.setup_ui(ui, window)
    if not app.styleSheet():  # styled like the real start-up: real glyphs, screenshots match the app
        appstyler(app)
        apply_app_theme(window, app, ui.app_path, "modern_theme.qss")
    ui.app_path = str(directory)
    ui.filename = os.path.join(str(directory), "example_data")
    ui.eeg_file_name = "example_data.mat"
    return app, window, ui


def _boot(directory):
    """Boot the app on the example recording in `directory`; returns (app, window, ui)."""
    from unittest import mock

    import scoringhero as sh
    from eeg.load_wrapper import load_wrapper

    app, window, ui = _build(directory)
    # A mismatch dialog would block forever on an invisible modal; exec returns at once
    # (no button clicked = cancel), so such a failure shows up as a failed test instead.
    with mock.patch.object(sh.QMessageBox, "exec", lambda self: sh.QMessageBox.Yes):
        load_wrapper(ui, "eeglab")
        wait_until_loaded(ui)
    return app, window, ui


def _dispose(app, window, ui):
    """Close and destroy the window and drop the recording; without this every test leaks
    ~250 MB (qt-connected lambdas keep `ui` alive past gc), which kills a CI runner at half the suite."""
    import gc

    from PySide6 import QtCore

    window.close()
    window.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)
    app.processEvents()
    ui.__dict__.clear()
    gc.collect()


@pytest.fixture
def wait_loaded():
    return wait_until_loaded



@pytest.fixture(scope="session")
def warm_example_dir(tmp_path_factory):
    """Example recording with an up-to-date disk cache (built once per session; the
    tracked cache may predate the code, so it is not copied)."""
    from unittest import mock

    import scoringhero as sh

    directory = tmp_path_factory.mktemp("warm_example")
    _copy_example(EXAMPLE_DIR, directory)
    (directory / "example_data.cache.pkl").unlink(missing_ok=True)
    app, window, ui = _boot(directory)
    with mock.patch.object(sh.QMessageBox, "exec", lambda self: sh.QMessageBox.Yes):
        window.close()
    app.processEvents()
    return directory


@pytest.fixture
def unloaded_ui(tmp_path):
    """The app window before any recording is opened."""
    app, window, ui = _build(tmp_path)
    yield ui
    _dispose(app, window, ui)


@pytest.fixture
def loaded_ui(tmp_path, monkeypatch, warm_example_dir):
    import scoringhero as sh

    _copy_example(warm_example_dir, tmp_path)
    app, window, ui = _boot(tmp_path)
    # Closing a partly scored recording asks for confirmation; answer yes instead of blocking.
    monkeypatch.setattr(sh.QMessageBox, "exec", lambda self: sh.QMessageBox.Yes)
    yield ui
    _dispose(app, window, ui)
