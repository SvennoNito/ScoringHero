"""What the status bar says about the displayed epoch."""

import os
from pathlib import Path
from typing import NamedTuple, Optional

from eeg.datatypes import scoring_path

from .clock_time_format import format_clock_time_hms, parse_start_time

MAX_NAME_LENGTH = 20


def comparison_display_name(path):
    """File stem of the comparison scoring, cut to MAX_NAME_LENGTH characters ending in '…'."""
    stem = Path(path).stem
    if len(stem) > MAX_NAME_LENGTH:
        return stem[: MAX_NAME_LENGTH - 1] + "…"
    return stem


class EpochStatus(NamedTuple):
    stage: str
    confidence: str
    comparison: Optional[str]  # "scorer2: N3"; None without a comparison covering this epoch
    disagrees: bool
    clock: str
    comparison_stage: Optional[str] = None  # the comparison's stage name, "Unscored" when it has none


def epoch_status(ui):
    """Status of the epoch in the middle of the signal panel (`ui.this_epoch` unless the
    view is scrolled between epochs): stage (Unscored when it has none), confidence
    ("Not sure" at 0, "—" when it has none), the comparison scoring's stage labelled by
    its name, and the clock time the epoch starts at."""
    epoch, scoring = ui.navigation.middle_epoch(), ui.scoring
    stage = scoring.stage(epoch)
    confidence = scoring.confidence(epoch)
    if confidence is None:
        confidence_text = "Confidence —"
    elif confidence == 0:
        confidence_text = "Not sure"
    else:
        confidence_text = f"Confidence {confidence * 100:.0f}%"

    comparison, comparison_stage, disagrees = None, None, False
    other = ui.scoring_comparison
    if other is not None and epoch < len(other):
        other_stage = other.stage(epoch)
        comparison_stage = "Unscored" if other_stage is None else other_stage
        comparison = f"{ui.comparison_name}: {comparison_stage}"
        disagrees = other_stage != stage

    start_s = parse_start_time(ui.config[0].get("Recording_start_time", "00:00"))
    clock = format_clock_time_hms(start_s + epoch * ui.config[0]["Epoch_length_s"])
    return EpochStatus(
        "Unscored" if stage is None else stage, confidence_text, comparison, disagrees, clock, comparison_stage
    )


class StatusBarState(NamedTuple):
    """Everything the status bar and the stage badge show."""

    epoch: int  # 0-based epoch the readout describes
    status: EpochStatus
    show_badge: bool
    badge_position: list
    badge_size: int
    save_failed: bool
    comparison_label: Optional[str]  # "Comparison: name"; None without a comparison scoring
    files: str


def status_bar_state(ui):
    """Read the status bar's content off the main window."""
    config = ui.config[0]
    comparison_label = None
    if ui.scoring_comparison is not None:
        comparison_label = f"Comparison: {ui.comparison_name}{getattr(ui, 'comparison_suffix', '')}"
    eeg = getattr(ui, "eeg_file_name", "")
    extra = getattr(ui, "eeg_extra_files", 0)
    eeg_text = f"{eeg} (+{extra})" if extra else eeg
    return StatusBarState(
        epoch=ui.navigation.middle_epoch(),
        status=epoch_status(ui),
        show_badge=config.get("Show_stage_badge", True),
        badge_position=config.get("Stage_badge_position", [0.5, 0.5]),
        badge_size=config.get("Stage_badge_size", 24),
        save_failed=ui.scoring_save_failed,
        comparison_label=comparison_label,
        files=f"EEG: {eeg_text}  ·  Scoring: {os.path.basename(scoring_path(ui))}",
    )
