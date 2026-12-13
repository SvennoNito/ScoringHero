"""Interactive scoring paths on the Scoring module, driven through the headless app."""


import pytest

from scoring_model.scoring import HUMAN, Scoring, disagreements, stage_digit
from utilities.jumps import jump
from utilities.score_not_sure import score_not_sure
from utilities.score_stage import score_stage
from utilities.hypnogram_data import hypnogram_data



@pytest.fixture
def ui(loaded_ui, monkeypatch):
    n, length = loaded_ui.numepo, loaded_ui.config[0]["Epoch_length_s"]
    loaded_ui.scoring = Scoring(n, length)
    loaded_ui.scoring_comparison = None
    monkeypatch.setattr(loaded_ui, "save_scoring", lambda: None)
    return loaded_ui


def test_score_stage_sets_human_stage_and_displayed_channels_and_advances(ui):
    ui.navigation.goto(3)
    score_stage("N2", ui)
    shown = [c["Channel_name"] for c in ui.config[1] if c["Display_on_screen"] == 1]
    assert ui.scoring.stage(3) == "N2"
    assert ui.scoring.source(3) == HUMAN
    assert ui.scoring.confidence(3) is None
    assert ui.scoring.channels(3) == shown
    assert ui.this_epoch == 4


def test_stage_key_shows_the_next_epoch_not_the_stage_just_written(ui):
    """The stage written must never flash in the badge: the view is on the next epoch
    before any label is refreshed."""
    ui.navigation.goto(3)
    ui.scoring.set(4, "REM", HUMAN)

    score_stage("N2", ui)

    assert ui.this_epoch == 4
    assert ui.StatusReadout.stage_badge.text() == "REM"  # epoch 4, not the N2 written


def test_stage_key_on_the_last_epoch_shows_the_stage_written(ui):
    ui.navigation.goto(ui.numepo - 1)

    score_stage("N2", ui)

    assert ui.this_epoch == ui.numepo - 1
    assert ui.StatusReadout.stage_badge.text() == "N2"


def test_clearing_stage_clears_source_and_channels(ui):
    ui.navigation.goto(0)
    score_stage("REM", ui)
    ui.navigation.goto(0)
    score_stage(None, ui)
    assert ui.scoring.stage(0) is None
    assert ui.scoring.source(0) is None
    assert ui.scoring.channels(0) == []


def test_not_sure_toggles_confidence_and_keeps_stage(ui):
    ui.navigation.goto(2)
    score_stage("N3", ui)
    ui.navigation.goto(2)
    score_not_sure(ui)
    assert ui.scoring.confidence(2) == 0
    assert ui.scoring.stage(2) == "N3"
    assert ui.scoring.source(2) == HUMAN
    assert ui.StatusReadout.confidence.text() == "Not sure"
    score_not_sure(ui)
    assert ui.scoring.confidence(2) is None


def test_not_sure_refreshes_hypnogram_and_status_bar(ui):
    """A confidence toggle goes through the one scoring-edit seam, so both panels follow
    it; score_not_sure used to leave the hypnogram behind."""
    ui.navigation.goto(3)
    score_stage("N2", ui)  # the hypnogram is drawn for this scoring
    ui.scoring.set(8, "REM", HUMAN)  # an edit the hypnogram has not been shown yet
    ui.navigation.goto(3)

    score_not_sure(ui)
    ui.flush_scoring()  # the hypnogram follows a stage edit within REFRESH_MS

    assert ui.StatusReadout.confidence.text() == "Not sure"
    ys = ui.HypnogramWidget.stage_items[stage_digit("REM")].getData()[1]
    assert [i // 2 for i, y in enumerate(ys) if y == 0 and i % 2 == 0] == [8]


def test_write_only_flush_keeps_the_hypnogram_redraw_pending(ui):
    """A flush that only writes the file (a close the user then cancels) must not swallow
    the deferred hypnogram redraw."""
    ui.navigation.goto(3)
    score_stage("N2", ui)
    ui.flush_scoring()
    ui.scoring.set(8, "REM", HUMAN)
    ui.navigation.goto(3)
    score_not_sure(ui)

    ui.flush_scoring(redraw=False)
    ui.flush_scoring()

    ys = ui.HypnogramWidget.stage_items[stage_digit("REM")].getData()[1]
    assert [i // 2 for i, y in enumerate(ys) if y == 0 and i % 2 == 0] == [8]


def test_jumps_find_next_and_wrap(ui):
    n = ui.numepo
    ui.scoring.set(range(n), "N2", "GSSC", 0.9, [])
    ui.scoring.set(5, "N3", HUMAN)
    ui.scoring.set(2, "N2", "GSSC", 0.1)
    ui.scoring.set(7, None)

    ui.navigation.goto(0)
    jump(ui, "unscored")
    assert ui.this_epoch == 7
    jump(ui, "unscored")  # single match found again from itself
    assert ui.this_epoch == 7

    ui.navigation.goto(3)
    jump(ui, "uncertain")  # wraps to 2
    assert ui.this_epoch == 2

    ui.navigation.goto(6)
    jump(ui, "human")  # wraps to 5
    assert ui.this_epoch == 5

    ui.navigation.goto(6)
    jump(ui, "transition")  # epoch 6 is N2; epoch 7 unscored
    assert ui.this_epoch == 7
    ui.navigation.goto(4)
    jump(ui, "transition")
    assert ui.this_epoch == 5


def test_jump_without_match_stays(ui):
    ui.scoring.set(range(ui.numepo), "N2", "GSSC", 0.9, [])
    ui.navigation.goto(4)
    jump(ui, "unscored")
    jump(ui, "uncertain")
    jump(ui, "human")
    jump(ui, "transition")
    assert ui.this_epoch == 4


def test_disagreement_follows_edits_of_primary(ui):
    n = ui.numepo
    ui.scoring.set(range(n), "N2", "GSSC", None, [])
    ui.scoring_comparison = Scoring(n, ui.scoring.epoch_length_s)
    ui.scoring_comparison.set(range(n), "N2", "x", None, [])
    ui.scoring_comparison.set([3, 8], "REM", "x")
    ui.comparison_name = "other"

    ui.navigation.goto(0)
    jump(ui, "disagreement")
    assert ui.this_epoch == 3
    ui.navigation.goto(3)
    score_stage("REM", ui)  # resolves epoch 3
    assert disagreements(ui.scoring, ui.scoring_comparison) == [8]
    ui.navigation.goto(3)
    jump(ui, "disagreement")
    assert ui.this_epoch == 8
    jump(ui, "disagreement")  # wraps to itself, the only one
    assert ui.this_epoch == 8


def test_hypnogram_overlay_follows_primary_edits(ui):
    n = ui.numepo
    ui.scoring.set(range(n), "N2", "GSSC", None, [])
    ui.scoring_comparison = Scoring(n, ui.scoring.epoch_length_s)
    ui.scoring_comparison.set(range(n), "N2", "x", None, [])
    ui.scoring_comparison.set([3, 8], "REM", "x")
    ui.HypnogramWidget.draw_hypnogram(hypnogram_data(ui))
    assert len(ui.HypnogramWidget.comparison_items) == 1
    ui.navigation.goto(3)
    score_stage("REM", ui)
    score_stage("REM", ui)  # epoch 4 now disagrees nowhere new; overlay keeps epoch 8 only
    ui.flush_scoring()
    item = ui.HypnogramWidget.comparison_items[0]
    ys = item.getData()[1]
    assert [i // 2 for i, y in enumerate(ys) if y == y and y == 0 and i % 2 == 0] == [8]


def test_comparison_stats_reflect_current_primary(ui, monkeypatch):
    n = ui.numepo
    ui.scoring.set(range(n), "N2", "GSSC", None, [])
    ui.scoring_comparison = Scoring(n, ui.scoring.epoch_length_s)
    ui.scoring_comparison.set(range(n), "N2", "x", None, [])
    ui.scoring_comparison.set([3, 8], "REM", "x")
    ui.navigation.goto(3)
    score_stage("REM", ui)

    from scoring import comparison_stats_window as mod

    texts = []
    monkeypatch.setattr(mod.QDialog, "exec", lambda self: texts.extend(
        l.text() for l in self.findChildren(mod.QLabel)))
    mod.comparison_stats_window(ui)
    assert any("Disagreements:</b> 1 epochs" in t for t in texts)
