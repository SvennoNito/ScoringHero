"""Parsing of BrainVision marker files (.vmrk) into event kinds."""

from eeg.import_brainvision_markers import parse_vmrk
from scoring_model.event_records import POINT_EVENT_DURATION_S

VMRK = """Brain Vision Data Exchange Marker File, Version 1.0
; a comment line
[Common Infos]
DataFile=recording.dat

[Marker Infos]
Mk1=Time 0,,1,0,0,0
Mk2=Stimulus,lights off,251,1,0,0
Mk3=Stimulus,stim,501,5,0,0
Mk4=Stimulus,stim,1001,5,0,0
Mk5=New Segment,,1,0,0,0
"""


def _write(tmp_path, text=VMRK):
    path = tmp_path / "recording.vmrk"
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_marker_kinds_keep_the_order_of_first_appearance(tmp_path):
    kinds = parse_vmrk(_write(tmp_path), 250)
    assert [kind.value for kind in kinds] == ["Time 0", "lights off", "stim", "New Segment"]
    assert [kind.default_label for kind in kinds] == [kind.value for kind in kinds]


def test_positions_are_one_based_samples_and_sizes_become_durations(tmp_path):
    kinds = {kind.value: kind.spans for kind in parse_vmrk(_write(tmp_path), 250)}
    assert kinds["stim"] == [(2.0, 2.02), (4.0, 4.02)]
    # a marker of one sample or none is a point event
    assert kinds["lights off"] == [(1.0, 1.0 + POINT_EVENT_DURATION_S)]


def test_lines_that_are_not_markers_are_ignored(tmp_path):
    assert parse_vmrk(_write(tmp_path, "Mk1=Stimulus\n[Marker Infos]\nnonsense\n"), 250) == []
