"""Physio (.tsv.gz) loader: rate-key alias matching, sidecar parsing, timestamp-anchor
alignment, per-file resampling, and zero-padding across a heterogeneous batch."""

import gzip
import json

import numpy as np
import pytest

from eeg.load_physio import find_sampling_rate, load_physio_batch, parse_physio_file


def _write_physio(directory, name, columns, units, rate_key, rate, rows):
    """rows: list of [unix_timestamp, *channel_values]."""
    sidecar = {rate_key: rate, "Columns": columns, "Units": units}
    with open(directory / f"{name}.json", "w", encoding="utf-8") as f:
        json.dump(sidecar, f)
    with gzip.open(directory / f"{name}.tsv.gz", "wt") as f:
        for row in rows:
            f.write("\t".join(str(v) for v in row) + "\n")
    return str(directory / f"{name}.tsv.gz")


@pytest.mark.parametrize("key", [
    "SamplingFrequency", "fs", "sRate", "sampling_rate", "SFreq",
    "Acquisition_Frequency", "DigitizationRate",
])
def test_find_sampling_rate_matches_aliases_case_insensitively(key):
    assert find_sampling_rate({key: 64, "Columns": ["unix_timestamp", "bvp"]}) == 64.0


def test_find_sampling_rate_raises_clear_error_when_absent():
    with pytest.raises(ValueError, match="sampling-rate"):
        find_sampling_rate({"Columns": ["unix_timestamp", "bvp"]})


def test_parse_physio_file_reads_channel_names_units_and_timestamps(tmp_path):
    path = _write_physio(
        tmp_path, "bvp", ["unix_timestamp", "bvp"], {"bvp": "nA"},
        "SamplingFrequency", 4, [[100.0, 1.0], [100.25, 2.0], [100.5, 3.0], [100.75, 4.0]],
    )
    parsed = parse_physio_file(path)
    assert parsed.channel_names == ["bvp"]
    assert parsed.units == ["nA"]
    assert parsed.srate == 4.0
    np.testing.assert_allclose(parsed.timestamps, [100.0, 100.25, 100.5, 100.75])
    np.testing.assert_allclose(parsed.data, [[1.0, 2.0, 3.0, 4.0]])


def test_parse_physio_file_converts_microsecond_timestamps_to_seconds(tmp_path):
    path = _write_physio(
        tmp_path, "acc", ["unix_timestamp", "x"], {"unix_timestamp": "microseconds", "x": "g"},
        "fs", 2, [[1_000_000, 0.1], [1_500_000, 0.2]],
    )
    parsed = parse_physio_file(path)
    np.testing.assert_allclose(parsed.timestamps, [1.0, 1.5])


def test_parse_physio_file_missing_sidecar_raises_clear_error(tmp_path):
    with gzip.open(tmp_path / "orphan.tsv.gz", "wt") as f:
        f.write("1.0\t2.0\n")
    with pytest.raises(ValueError, match="sidecar"):
        parse_physio_file(str(tmp_path / "orphan.tsv.gz"))


def test_parse_physio_file_unparseable_json_raises_clear_error(tmp_path):
    (tmp_path / "bad.json").write_text("{not json", encoding="utf-8")
    with gzip.open(tmp_path / "bad.tsv.gz", "wt") as f:
        f.write("1.0\t2.0\n")
    with pytest.raises(ValueError, match="parse"):
        parse_physio_file(str(tmp_path / "bad.tsv.gz"))


def test_parse_physio_file_unrecognized_rate_key_raises_clear_error(tmp_path):
    path = _write_physio(
        tmp_path, "x", ["unix_timestamp", "x"], {}, "weird_key", 10, [[0.0, 1.0]],
    )
    with pytest.raises(ValueError, match="sampling-rate"):
        parse_physio_file(path)


def test_batch_concatenates_channels_in_file_order(tmp_path):
    f1 = _write_physio(
        tmp_path, "bvp", ["unix_timestamp", "bvp"], {"bvp": "nA"}, "fs", 4,
        [[0.0, 1.0], [0.25, 2.0], [0.5, 3.0], [0.75, 4.0]],
    )
    f2 = _write_physio(
        tmp_path, "temp", ["unix_timestamp", "temp"], {"temp": "C"}, "fs", 4,
        [[0.0, 10.0], [0.25, 11.0], [0.5, 12.0], [0.75, 13.0]],
    )
    eeg_data, srate, names, units = load_physio_batch([f1, f2])
    assert names == ["bvp", "temp"]
    assert units == ["nA", "C"]
    assert srate == 4
    assert eeg_data.shape == (2, 4)
    np.testing.assert_allclose(eeg_data[0], [1.0, 2.0, 3.0, 4.0])
    np.testing.assert_allclose(eeg_data[1], [10.0, 11.0, 12.0, 13.0])


def test_batch_resamples_to_highest_native_rate(tmp_path):
    fast = _write_physio(
        tmp_path, "fast", ["unix_timestamp", "f"], {}, "fs", 4,
        [[0.0, 1.0], [0.25, 2.0], [0.5, 3.0], [0.75, 4.0]],
    )
    slow = _write_physio(
        tmp_path, "slow", ["unix_timestamp", "s"], {}, "fs", 2,
        [[0.0, 10.0], [0.5, 20.0]],
    )
    eeg_data, srate, names, units = load_physio_batch([fast, slow])
    assert srate == 4
    assert eeg_data.shape[1] == 4  # slow channel resampled 2 Hz -> 4 Hz, same duration


def test_batch_aligns_files_on_shared_unix_timestamp(tmp_path):
    # anchor file starts at t=0.0; the other starts 0.5 s later -> 2 zero samples at 4 Hz
    early = _write_physio(
        tmp_path, "early", ["unix_timestamp", "e"], {}, "fs", 4,
        [[0.0, 1.0], [0.25, 2.0], [0.5, 3.0], [0.75, 4.0]],
    )
    late = _write_physio(
        tmp_path, "late", ["unix_timestamp", "l"], {}, "fs", 4,
        [[0.5, 5.0], [0.75, 6.0]],
    )
    eeg_data, srate, names, units = load_physio_batch([early, late])
    np.testing.assert_allclose(eeg_data[0], [1.0, 2.0, 3.0, 4.0])
    np.testing.assert_allclose(eeg_data[1], [0.0, 0.0, 5.0, 6.0])


def test_batch_zero_pads_shorter_channels_to_batch_longest(tmp_path):
    long_file = _write_physio(
        tmp_path, "long", ["unix_timestamp", "a"], {}, "fs", 4,
        [[0.0, 1.0], [0.25, 2.0], [0.5, 3.0], [0.75, 4.0]],
    )
    short_file = _write_physio(
        tmp_path, "short", ["unix_timestamp", "b"], {}, "fs", 4,
        [[0.0, 9.0], [0.25, 8.0]],
    )
    eeg_data, srate, names, units = load_physio_batch([long_file, short_file])
    assert eeg_data.shape == (2, 4)
    np.testing.assert_allclose(eeg_data[1], [9.0, 8.0, 0.0, 0.0])
