"""The physio import's decisions, without Qt: what has to be asked and what each
answer means (see eeg.physio_intake)."""

import gzip
import json

import numpy as np
import pytest

from eeg import physio_intake
from eeg.load_physio import LengthMismatch


def _write(directory, name, columns, rows, sidecar=True):
    if sidecar:
        with open(directory / f"{name}.json", "w", encoding="utf-8") as f:
            json.dump({"SamplingFrequency": 4, "Columns": columns}, f)
    with gzip.open(directory / f"{name}.tsv.gz", "wt") as f:
        for row in rows:
            f.write("\t".join(str(v) for v in row) + "\n")
    return str(directory / f"{name}.tsv.gz")


def test_only_files_without_a_sidecar_are_asked_about(tmp_path):
    known = _write(tmp_path, "ppg", ["unix_timestamp", "ppg"], [[0.0, 1.0], [0.25, 2.0]])
    unknown = _write(tmp_path, "bvp", [], [[0.0, 1.0], [0.25, 2.0]], sidecar=False)

    asked = physio_intake.questions([known, unknown])

    assert [q.path for q in asked] == [unknown]
    assert asked[0].name == "bvp.tsv.gz"
    assert asked[0].default_names == ["bvp"]


def test_a_signal_answer_needs_a_positive_sampling_rate():
    assert physio_intake.signal("bvp.tsv.gz", 64, ["bvp"]) == ("signal", 64, ["bvp"])
    for bad in (None, 0, -1):
        with pytest.raises(ValueError, match="positive sampling rate"):
            physio_intake.signal("bvp.tsv.gz", bad, ["bvp"])


def _mismatch(existing_length=100, new_length=160, srate=1.0):
    return LengthMismatch(
        resampled_existing=np.ones((2, existing_length)),
        new_data=np.full((1, new_length), 2.0),
        target_srate=srate,
        new_channel_names=["bvp"],
        new_units=["n/a"],
        event_values=[],
        existing_length=existing_length,
        new_length=new_length,
    )


def test_the_question_names_both_lengths_in_epochs():
    assert physio_intake.mismatch_epochs(_mismatch(), epoch_length_s=10) == (10, 16)


def test_truncate_cuts_the_batch_to_the_open_recording():
    result, extend_requested = physio_intake.resolve_mismatch(_mismatch(), "truncate")
    combined = result[0]
    assert combined.shape == (3, 100)
    assert extend_requested is False
    assert np.all(combined[2] == 2.0)


def test_extend_zero_pads_the_open_recording_to_the_batch():
    result, extend_requested = physio_intake.resolve_mismatch(_mismatch(), "extend")
    combined = result[0]
    assert combined.shape == (3, 160)
    assert extend_requested is True
    assert np.all(combined[0][:100] == 1.0) and np.all(combined[0][100:] == 0.0)
    assert np.all(combined[2] == 2.0)
