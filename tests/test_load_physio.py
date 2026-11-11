"""Physio (.tsv.gz) loader: rate-key alias matching, sidecar parsing, timestamp-anchor
alignment, per-file resampling, and zero-padding across a heterogeneous batch."""

import gzip
import json

import numpy as np
import pytest

from eeg.load_physio import (
    LengthMismatch,
    add_physio_batch_with_resolutions,
    classify_physio_file,
    default_signal_overrides,
    find_sampling_rate,
    load_physio_batch,
    load_physio_batch_with_resolutions,
    parse_physio_events_file,
    parse_physio_events_file_no_sidecar,
    parse_physio_file,
)


def _write_physio(directory, name, columns, units, rate_key, rate, rows):
    """rows: list of [unix_timestamp, *channel_values]. `units` maps column name ->
    unit string, each becoming its own per-column sidecar entry (matching real
    BIDS/Empatica sidecars, e.g. sidecar["bvp"] = {"Units": "nA"})."""
    sidecar = {rate_key: rate, "Columns": columns}
    for column, unit in (units or {}).items():
        sidecar[column] = {"Units": unit}
    with open(directory / f"{name}.json", "w", encoding="utf-8") as f:
        json.dump(sidecar, f)
    with gzip.open(directory / f"{name}.tsv.gz", "wt") as f:
        for row in rows:
            f.write("\t".join(str(v) for v in row) + "\n")
    return str(directory / f"{name}.tsv.gz")


def _write_physio_event(directory, name, categorical_column, rows, levels=None, units=None):
    """rows: list of [onset, raw_value]."""
    sidecar = {"Columns": ["onset", categorical_column]}
    if levels is not None:
        sidecar["Levels"] = levels
    for column, unit in (units or {}).items():
        sidecar[column] = {"Units": unit}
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
    eeg_data, srate, names, units, event_values = load_physio_batch([f1, f2])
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
    eeg_data, srate, names, units, event_values = load_physio_batch([fast, slow])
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
    eeg_data, srate, names, units, event_values = load_physio_batch([early, late])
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
    eeg_data, srate, names, units, event_values = load_physio_batch([long_file, short_file])
    assert eeg_data.shape == (2, 4)
    np.testing.assert_allclose(eeg_data[1], [9.0, 8.0, 0.0, 0.0])


def test_classify_physio_file_with_rate_key_is_signal(tmp_path):
    path = _write_physio(
        tmp_path, "bvp", ["unix_timestamp", "bvp"], {}, "fs", 4, [[0.0, 1.0]],
    )
    assert classify_physio_file(path) == "signal"


def test_classify_physio_file_without_rate_key_but_onset_shape_is_event(tmp_path):
    path = _write_physio_event(
        tmp_path, "markers", "trial_type", [[0.0, "loud"], [1.0, "soft"]],
    )
    assert classify_physio_file(path) == "event"


def test_classify_physio_file_without_rate_key_or_recognized_shape_raises_clear_error(tmp_path):
    path = _write_physio(
        tmp_path, "x", ["unix_timestamp", "x"], {}, "weird_key", 10, [[0.0, 1.0]],
    )
    with pytest.raises(ValueError, match="sampling-rate"):
        classify_physio_file(path)


def test_parse_physio_events_file_reads_onsets_and_values(tmp_path):
    path = _write_physio_event(
        tmp_path, "markers", "trial_type",
        [[10.0, "loud"], [20.0, "soft"], [30.0, "loud"]],
        levels={"loud": "Loud tone", "soft": "Soft tone"},
    )
    parsed = parse_physio_events_file(path)
    np.testing.assert_allclose(parsed.timestamps, [10.0, 20.0, 30.0])
    assert parsed.values == ["loud", "soft", "loud"]
    assert parsed.levels == {"loud": "Loud tone", "soft": "Soft tone"}


def test_parse_physio_events_file_converts_microsecond_onsets_to_seconds(tmp_path):
    path = _write_physio_event(
        tmp_path, "markers", "trial_type",
        [[1_000_000, "a"], [2_500_000, "b"]],
        units={"onset": "microseconds"},
    )
    parsed = parse_physio_events_file(path)
    np.testing.assert_allclose(parsed.timestamps, [1.0, 2.5])


def test_batch_with_only_event_files_has_no_signal_and_lists_every_distinct_value(tmp_path):
    path = _write_physio_event(
        tmp_path, "markers", "trial_type",
        [[0.0, "loud"], [1.0, "soft"], [2.0, "loud"], [3.0, "unlisted"]],
        levels={"loud": "Loud tone", "soft": "Soft tone"},
    )
    eeg_data, srate, names, units, event_values = load_physio_batch([path])
    assert srate is None
    assert names == [] and units == []
    assert [e.value for e in event_values] == ["loud", "soft", "unlisted"]
    by_value = {e.value: e for e in event_values}
    assert by_value["loud"].default_label == "Loud tone"
    assert by_value["soft"].default_label == "Soft tone"
    assert by_value["unlisted"].default_label == "unlisted"  # not in Levels: raw value
    np.testing.assert_allclose(by_value["loud"].onsets, [0.0, 2.0])
    np.testing.assert_allclose(by_value["soft"].onsets, [1.0])


def test_batch_interleaves_event_onsets_with_signal_on_shared_anchor(tmp_path):
    # the event's first onset (t=0.0) is earlier than the signal's first sample
    # (t=0.5), so it becomes the batch anchor and the signal gets zero-padded.
    signal = _write_physio(
        tmp_path, "sig", ["unix_timestamp", "s"], {}, "fs", 4,
        [[0.5, 1.0], [0.75, 2.0], [1.0, 3.0], [1.25, 4.0]],
    )
    events = _write_physio_event(
        tmp_path, "markers", "trial_type", [[0.0, "a"], [1.0, "a"]],
    )
    eeg_data, srate, names, units, event_values = load_physio_batch([signal, events])
    assert srate == 4
    assert names == ["s"]
    np.testing.assert_allclose(eeg_data[0], [0.0, 0.0, 1.0, 2.0, 3.0, 4.0])
    assert len(event_values) == 1
    np.testing.assert_allclose(event_values[0].onsets, [0.0, 1.0])


def _write_no_sidecar(directory, name, rows):
    """rows: list of lists of values (numbers or strings); no sidecar JSON at all."""
    with gzip.open(directory / f"{name}.tsv.gz", "wt") as f:
        for row in rows:
            f.write("\t".join(str(v) for v in row) + "\n")
    return str(directory / f"{name}.tsv.gz")


def test_classify_physio_file_with_no_sidecar_at_all_is_unknown(tmp_path):
    path = _write_no_sidecar(tmp_path, "orphan", [[0.0, 1.0], [0.25, 2.0]])
    assert classify_physio_file(path) == "unknown"


def test_default_signal_overrides_single_channel_uses_filename_stem(tmp_path):
    path = _write_no_sidecar(tmp_path, "bvp_recording", [[0.0, 1.0], [0.25, 2.0]])
    n_channels, names = default_signal_overrides(path)
    assert n_channels == 1
    assert names == ["bvp_recording"]


def test_default_signal_overrides_multiple_channels_append_index(tmp_path):
    path = _write_no_sidecar(tmp_path, "acc", [[0.0, 1.0, 2.0, 3.0]])
    n_channels, names = default_signal_overrides(path)
    assert n_channels == 3
    assert names == ["acc_1", "acc_2", "acc_3"]


def test_parse_physio_file_with_explicit_rate_and_names_skips_sidecar(tmp_path):
    path = _write_no_sidecar(tmp_path, "bvp", [[0.0, 1.0], [0.25, 2.0], [0.5, 3.0]])
    parsed = parse_physio_file(path, srate=4.0, channel_names=["bvp"])
    assert parsed.srate == 4.0
    assert parsed.channel_names == ["bvp"]
    assert parsed.units == [""]
    np.testing.assert_allclose(parsed.timestamps, [0.0, 0.25, 0.5])
    np.testing.assert_allclose(parsed.data, [[1.0, 2.0, 3.0]])


def test_parse_physio_events_file_no_sidecar_has_empty_levels_and_assumes_seconds(tmp_path):
    path = _write_no_sidecar(tmp_path, "markers", [[5.0, "loud"], [35.0, "soft"]])
    parsed = parse_physio_events_file_no_sidecar(path)
    assert parsed.levels == {}
    assert parsed.values == ["loud", "soft"]
    np.testing.assert_allclose(parsed.timestamps, [5.0, 35.0])


def test_load_physio_batch_raises_clear_error_for_unresolved_unknown_file(tmp_path):
    path = _write_no_sidecar(tmp_path, "orphan", [[0.0, 1.0]])
    with pytest.raises(ValueError, match="no sidecar JSON"):
        load_physio_batch_with_resolutions([path], {})
    with pytest.raises(ValueError, match="no sidecar JSON"):
        load_physio_batch([path])


def test_batch_with_resolutions_signal_override_imports_like_a_normal_signal_file(tmp_path):
    path = _write_no_sidecar(
        tmp_path, "bvp", [[0.0, 1.0], [0.25, 2.0], [0.5, 3.0], [0.75, 4.0]]
    )
    eeg_data, srate, names, units, event_values = load_physio_batch_with_resolutions(
        [path], {path: ("signal", 4.0, ["bvp"])}
    )
    assert srate == 4
    assert names == ["bvp"]
    assert units == [""]
    np.testing.assert_allclose(eeg_data[0], [1.0, 2.0, 3.0, 4.0])
    assert event_values == []


def test_batch_with_resolutions_event_override_falls_back_to_raw_value_label(tmp_path):
    path = _write_no_sidecar(tmp_path, "markers", [[0.0, "loud"], [1.0, "soft"]])
    eeg_data, srate, names, units, event_values = load_physio_batch_with_resolutions(
        [path], {path: ("event",)}
    )
    assert srate is None
    assert [e.value for e in event_values] == ["loud", "soft"]
    assert [e.default_label for e in event_values] == ["loud", "soft"]


def test_batch_with_resolutions_mixes_all_four_resolution_paths_in_one_aligned_batch(tmp_path):
    # sidecar-Signal: anchor at t=0.0
    sidecar_signal = _write_physio(
        tmp_path, "sidecar_sig", ["unix_timestamp", "sig1"], {}, "fs", 4,
        [[0.0, 1.0], [0.25, 2.0], [0.5, 3.0], [0.75, 4.0]],
    )
    # sidecar-Event
    sidecar_event = _write_physio_event(
        tmp_path, "sidecar_evt", "trial_type", [[0.25, "loud"]], levels={"loud": "Loud tone"},
    )
    # prompted-Signal (no sidecar at all): starts 0.25s later than anchor -> 1-sample pad at 4Hz
    prompted_signal_path = _write_no_sidecar(
        tmp_path, "prompted_sig", [[0.25, 10.0], [0.5, 20.0], [0.75, 30.0]]
    )
    # prompted-Event (no sidecar at all)
    prompted_event_path = _write_no_sidecar(tmp_path, "prompted_evt", [[0.5, "soft"]])

    resolutions = {
        prompted_signal_path: ("signal", 4.0, ["sig2"]),
        prompted_event_path: ("event",),
    }
    eeg_data, srate, names, units, event_values = load_physio_batch_with_resolutions(
        [sidecar_signal, sidecar_event, prompted_signal_path, prompted_event_path], resolutions,
    )
    assert srate == 4
    assert names == ["sig1", "sig2"]
    assert eeg_data.shape == (2, 4)
    np.testing.assert_allclose(eeg_data[0], [1.0, 2.0, 3.0, 4.0])
    np.testing.assert_allclose(eeg_data[1], [0.0, 10.0, 20.0, 30.0])
    by_value = {e.value: e for e in event_values}
    assert by_value["loud"].default_label == "Loud tone"
    np.testing.assert_allclose(by_value["loud"].onsets, [0.25])
    assert by_value["soft"].default_label == "soft"
    np.testing.assert_allclose(by_value["soft"].onsets, [0.5])


def test_add_batch_appends_new_channel_when_rates_match(tmp_path):
    existing_data = np.array([[1.0, 2.0, 3.0, 4.0]])
    path = _write_physio(
        tmp_path, "acc", ["unix_timestamp", "acc"], {}, "fs", 4,
        [[0.0, 10.0], [0.25, 20.0], [0.5, 30.0], [0.75, 40.0]],
    )
    combined, srate, names, units, event_values = add_physio_batch_with_resolutions(
        [path], {}, existing_data, 4,
    )
    assert srate == 4
    assert names == ["acc"]
    assert units == [""]
    assert event_values == []
    assert combined.shape == (2, 4)
    np.testing.assert_allclose(combined[0], [1.0, 2.0, 3.0, 4.0])
    np.testing.assert_allclose(combined[1], [10.0, 20.0, 30.0, 40.0])


def test_add_batch_resamples_incoming_up_to_the_open_recordings_higher_rate(tmp_path):
    existing_data = np.array([[1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0]])
    path = _write_physio(
        tmp_path, "acc", ["unix_timestamp", "acc"], {}, "fs", 4,
        [[0.0, 10.0], [0.25, 20.0], [0.5, 30.0], [0.75, 40.0]],
    )
    combined, srate, names, units, event_values = add_physio_batch_with_resolutions(
        [path], {}, existing_data, 8,
    )
    assert srate == 8
    assert combined.shape == (2, 8)
    np.testing.assert_allclose(combined[0], existing_data[0])  # existing untouched


def test_add_batch_resamples_the_open_recording_up_when_incoming_native_rate_is_higher(tmp_path):
    existing_data = np.array([[1.0, 2.0, 3.0, 4.0]])  # 1 s at 4 Hz
    path = _write_physio(
        tmp_path, "acc", ["unix_timestamp", "acc"], {}, "fs", 8,
        [[i * 0.125, (i + 1) * 10.0] for i in range(8)],
    )
    combined, srate, names, units, event_values = add_physio_batch_with_resolutions(
        [path], {}, existing_data, 4,
    )
    assert srate == 8
    assert combined.shape == (2, 8)  # existing resampled 4 Hz -> 8 Hz
    np.testing.assert_allclose(combined[1], [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0])


def test_add_batch_shorter_than_the_open_recording_is_zero_padded_without_prompting(tmp_path):
    existing_data = np.array([[1.0, 2.0, 3.0, 4.0]])  # 4 samples at 4 Hz
    path = _write_physio(
        tmp_path, "acc", ["unix_timestamp", "acc"], {}, "fs", 4,
        [[0.0, 10.0], [0.25, 20.0], [0.5, 30.0]],  # only 3 samples
    )
    combined, srate, names, units, event_values = add_physio_batch_with_resolutions(
        [path], {}, existing_data, 4,
    )
    assert combined.shape == (2, 4)
    np.testing.assert_allclose(combined[1], [10.0, 20.0, 30.0, 0.0])  # zero-padded to fit


def test_add_batch_longer_than_the_open_recording_returns_a_length_mismatch(tmp_path):
    existing_data = np.array([[1.0, 2.0, 3.0, 4.0]])  # 4 samples at 4 Hz
    path = _write_physio(
        tmp_path, "acc", ["unix_timestamp", "acc"], {}, "fs", 4,
        [[0.0, 10.0], [0.25, 20.0], [0.5, 30.0], [0.75, 40.0], [1.0, 50.0]],  # 5 samples
    )
    result = add_physio_batch_with_resolutions([path], {}, existing_data, 4)
    assert isinstance(result, LengthMismatch)
    assert result.existing_length == 4
    assert result.new_length == 5
    assert result.target_srate == 4
    np.testing.assert_allclose(result.resampled_existing[0], [1.0, 2.0, 3.0, 4.0])
    np.testing.assert_allclose(result.new_data[0], [10.0, 20.0, 30.0, 40.0, 50.0])
    assert result.new_channel_names == ["acc"]


def test_add_batch_event_only_batch_leaves_existing_data_and_rate_untouched(tmp_path):
    existing_data = np.array([[1.0, 2.0, 3.0, 4.0, 5.0]])
    path = _write_physio_event(
        tmp_path, "markers", "trial_type", [[0.0, "loud"], [1.0, "soft"]],
    )
    combined, srate, names, units, event_values = add_physio_batch_with_resolutions(
        [path], {}, existing_data, 10,
    )
    assert combined is existing_data
    assert srate == 10
    assert names == []
    assert units == []
    assert [e.value for e in event_values] == ["loud", "soft"]
