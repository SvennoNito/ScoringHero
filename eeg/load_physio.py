"""Physiological signal (.tsv.gz) parsing and batch assembly.

Pure, Qt-free module: parses one physio file (tsv.gz data + its sidecar JSON) as either
a Signal (a sampling-rate key is found) or an Event file (no recognized rate key, but an
`onset` + one categorical column), and assembles a batch of heterogeneous physio files
into one recording. Signal files are aligned on their shared absolute unix_timestamp
column, resampled to the batch's highest native rate, and zero-padded to the batch's
longest resulting channel; Event files contribute onset times (seconds, relative to the
same shared anchor) for every distinct value found in their categorical column.
"""

import gzip
import json
import os
from collections import namedtuple

import numpy as np

from .resample import resample_to_rate

TIMESTAMP_COLUMN = "unix_timestamp"
ONSET_COLUMN = "onset"

# Sampling-rate sidecar keys this loader recognizes, after lowercasing and stripping
# underscores/spaces.
RATE_KEY_ALIASES = {
    "samplingfrequency",
    "fs",
    "srate",
    "samplingrate",
    "sfreq",
    "acquisitionfrequency",
    "digitizationrate",
}

_TIME_UNIT_TO_SECONDS = {
    "s": 1.0, "sec": 1.0, "secs": 1.0, "second": 1.0, "seconds": 1.0,
    "ms": 1e-3, "millisecond": 1e-3, "milliseconds": 1e-3,
    "us": 1e-6, "microsecond": 1e-6, "microseconds": 1e-6,
    "ns": 1e-9, "nanosecond": 1e-9, "nanoseconds": 1e-9,
}


def _normalize_key(key):
    return str(key).lower().replace("_", "").replace(" ", "")


def find_sampling_rate(sidecar):
    """Return the sampling rate declared in a sidecar JSON dict, matching any
    recognized rate key alias case-insensitively. Raises ValueError if none is
    found or the value isn't numeric."""
    for key, value in sidecar.items():
        if _normalize_key(key) in RATE_KEY_ALIASES:
            try:
                return float(value)
            except (TypeError, ValueError):
                raise ValueError(
                    f"Sampling rate key '{key}' has a non-numeric value: {value!r}"
                )
    raise ValueError(
        "No recognized sampling-rate key found in sidecar JSON "
        f"(looked for: {', '.join(sorted(RATE_KEY_ALIASES))})"
    )


def _column_scale(column, units):
    """Seconds-per-unit factor for an absolute-clock column (unix_timestamp or onset)
    from the sidecar's Units mapping (defaults to seconds if unspecified)."""
    if not units:
        return 1.0
    for key, value in units.items():
        if _normalize_key(key) == _normalize_key(column):
            normalized = _normalize_key(value)
            if normalized not in _TIME_UNIT_TO_SECONDS:
                raise ValueError(f"Unrecognized {column} unit: {value!r}")
            return _TIME_UNIT_TO_SECONDS[normalized]
    return 1.0


def _is_event_columns(columns):
    """An Event sidecar declares exactly `onset` + one categorical column."""
    return len(columns) == 2 and columns[0] == ONSET_COLUMN


class ParsedPhysioFile:
    """One parsed Signal .tsv.gz + sidecar JSON: channel names/units/native rate,
    absolute timestamps in seconds, and per-channel data (n_channels x n_samples)."""

    def __init__(self, filename, channel_names, units, srate, timestamps, data):
        self.filename = filename
        self.channel_names = channel_names
        self.units = units
        self.srate = srate
        self.timestamps = timestamps
        self.data = data


class ParsedPhysioEvents:
    """One parsed Event .tsv.gz + sidecar JSON: absolute onset timestamps (seconds) and
    the categorical value at each onset, plus any Levels descriptions the sidecar
    declares for raw values (not every value appearing in the data need be listed)."""

    def __init__(self, filename, timestamps, values, levels):
        self.filename = filename
        self.timestamps = timestamps
        self.values = values
        self.levels = levels


# One distinct categorical value found across a batch's Event files: `default_label` is
# the sidecar's Levels description if any file declares one, else the raw value; `onsets`
# are every matching row's onset (seconds, relative to the batch's anchor), in the order
# encountered.
EventValue = namedtuple("EventValue", "value default_label onsets")


def _sidecar_path(tsv_gz_path):
    if tsv_gz_path.lower().endswith(".tsv.gz"):
        return tsv_gz_path[: -len(".tsv.gz")] + ".json"
    return os.path.splitext(tsv_gz_path)[0] + ".json"


def _read_sidecar(tsv_gz_path):
    """Read and validate the sidecar JSON next to a .tsv.gz file. Raises ValueError with
    a clear message on a missing, unparseable, or non-object sidecar."""
    name = os.path.basename(tsv_gz_path)
    sidecar_path = _sidecar_path(tsv_gz_path)
    if not os.path.exists(sidecar_path):
        raise ValueError(
            f"Missing sidecar JSON for '{name}' (expected '{os.path.basename(sidecar_path)}')"
        )
    try:
        with open(sidecar_path, "r", encoding="utf-8") as f:
            sidecar = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        raise ValueError(f"Could not parse sidecar JSON '{os.path.basename(sidecar_path)}': {e}") from e
    if not isinstance(sidecar, dict):
        raise ValueError(f"Sidecar JSON '{os.path.basename(sidecar_path)}' is not a JSON object")
    return sidecar


def classify_physio_file(tsv_gz_path):
    """Return "signal" or "event" for a .tsv.gz file from its sidecar JSON: a recognized
    sampling-rate key makes it a Signal; no rate key but an `onset` + one categorical
    column makes it an Event. Raises ValueError (missing/unparseable sidecar, or neither
    shape recognized) otherwise."""
    sidecar = _read_sidecar(tsv_gz_path)
    try:
        find_sampling_rate(sidecar)
        return "signal"
    except ValueError:
        columns = sidecar.get("Columns")
        if columns and _is_event_columns(columns):
            return "event"
        raise


def parse_physio_file(tsv_gz_path):
    """Parse one Signal .tsv.gz file and its sidecar .json into a ParsedPhysioFile.

    Raises ValueError with a clear message on a missing, unparseable, or unrecognized
    sidecar, or a column-count mismatch between the sidecar and the data.
    """
    name = os.path.basename(tsv_gz_path)
    sidecar_path = _sidecar_path(tsv_gz_path)
    sidecar = _read_sidecar(tsv_gz_path)
    srate = find_sampling_rate(sidecar)

    columns = sidecar.get("Columns")
    if not columns:
        raise ValueError(f"Sidecar JSON '{os.path.basename(sidecar_path)}' has no 'Columns' entry")
    if columns[0] != TIMESTAMP_COLUMN:
        raise ValueError(
            f"Sidecar JSON '{os.path.basename(sidecar_path)}' expects first column "
            f"'{TIMESTAMP_COLUMN}', got '{columns[0]}'"
        )
    channel_names = list(columns[1:])
    if not channel_names:
        raise ValueError(f"Sidecar JSON '{os.path.basename(sidecar_path)}' declares no signal columns")
    units_map = sidecar.get("Units", {}) or {}
    channel_units = [units_map.get(name_, "") for name_ in channel_names]

    try:
        with gzip.open(tsv_gz_path, "rt") as f:
            raw = np.loadtxt(f, delimiter="\t")
    except OSError as e:
        raise ValueError(f"Could not read '{name}': {e}") from e
    if raw.ndim == 1:
        raw = raw.reshape(1, -1)
    if raw.shape[1] != len(columns):
        raise ValueError(
            f"'{name}' has {raw.shape[1]} columns, but sidecar declares {len(columns)}"
        )

    scale = _column_scale(TIMESTAMP_COLUMN, units_map)
    timestamps = raw[:, 0] * scale
    data = np.ascontiguousarray(raw[:, 1:].T)

    return ParsedPhysioFile(tsv_gz_path, channel_names, channel_units, srate, timestamps, data)


def parse_physio_events_file(tsv_gz_path):
    """Parse one Event .tsv.gz file and its sidecar .json into a ParsedPhysioEvents:
    absolute onset timestamps in seconds and the categorical value at each onset.

    Raises ValueError with a clear message on a missing/unparseable sidecar, a sidecar
    that isn't the recognized Event shape, or a column-count mismatch with the data.
    """
    name = os.path.basename(tsv_gz_path)
    sidecar_path = _sidecar_path(tsv_gz_path)
    sidecar = _read_sidecar(tsv_gz_path)

    columns = sidecar.get("Columns")
    if not columns or not _is_event_columns(columns):
        raise ValueError(
            f"Sidecar JSON '{os.path.basename(sidecar_path)}' is not a recognized Event "
            f"shape (expected 'Columns': ['{ONSET_COLUMN}', <categorical column>])"
        )
    units_map = sidecar.get("Units", {}) or {}
    levels = {str(k): v for k, v in (sidecar.get("Levels", {}) or {}).items()}

    try:
        with gzip.open(tsv_gz_path, "rt") as f:
            rows = [line.rstrip("\n").split("\t") for line in f if line.strip()]
    except OSError as e:
        raise ValueError(f"Could not read '{name}': {e}") from e
    for row in rows:
        if len(row) != len(columns):
            raise ValueError(
                f"'{name}' has {len(row)} columns, but sidecar declares {len(columns)}"
            )

    scale = _column_scale(ONSET_COLUMN, units_map)
    timestamps = np.array([float(row[0]) for row in rows], dtype=float) * scale
    values = [row[1] for row in rows]

    return ParsedPhysioEvents(tsv_gz_path, timestamps, values, levels)


def _merge_event_values(parsed_events, anchor):
    """Merge parsed Event files' categorical rows into one distinct-value list (across
    the whole batch), in order of first appearance; onsets are seconds relative to
    `anchor`. A value's default label is its first file's Levels description, else the
    raw value itself."""
    order = []
    onsets_by_value = {}
    label_by_value = {}
    for p in parsed_events:
        for value, onset in zip(p.values, p.timestamps):
            if value not in onsets_by_value:
                order.append(value)
                onsets_by_value[value] = []
                label_by_value[value] = p.levels.get(value, value)
            onsets_by_value[value].append(onset - anchor)
    return [EventValue(value, label_by_value[value], onsets_by_value[value]) for value in order]


def load_physio_batch(filenames):
    """Parse and align a batch of physio .tsv.gz files into one recording.

    Each Signal file is resampled to the batch's highest native rate, aligned on the
    shared absolute unix_timestamp/onset column (the earliest timestamp across the whole
    batch, Signal and Event files alike, lands at sample 0 / time 0), and zero-padded to
    the batch's longest resulting channel. Returns (eeg_data, srate, channel_names,
    units, event_values): eeg_data/srate/channel_names/units are empty/None if the batch
    has no Signal file; event_values is the batch's merged EventValue list (empty if the
    batch has no Event file). Signal/Event classification and slot assignment for the
    Event values are the caller's job.
    """
    if not filenames:
        raise ValueError("No physio files to load")

    kinds = [classify_physio_file(f) for f in filenames]
    parsed_signal = [parse_physio_file(f) for f, kind in zip(filenames, kinds) if kind == "signal"]
    parsed_events = [parse_physio_events_file(f) for f, kind in zip(filenames, kinds) if kind == "event"]
    anchor = min(p.timestamps[0] for p in (*parsed_signal, *parsed_events))

    if parsed_signal:
        srate = int(round(max(p.srate for p in parsed_signal)))
        aligned = []
        for p in parsed_signal:
            data = resample_to_rate(p.data, p.srate, srate)
            offset = int(round((p.timestamps[0] - anchor) * srate))
            if offset > 0:
                data = np.pad(data, ((0, 0), (offset, 0)), mode="constant")
            aligned.append(data)

        max_len = max(d.shape[1] for d in aligned)
        channels = []
        channel_names = []
        units = []
        for p, data in zip(parsed_signal, aligned):
            if data.shape[1] < max_len:
                data = np.pad(data, ((0, 0), (0, max_len - data.shape[1])), mode="constant")
            channels.append(data)
            channel_names.extend(p.channel_names)
            units.extend(p.units)

        eeg_data = np.vstack(channels)
    else:
        srate = None
        eeg_data = np.zeros((0, 0))
        channel_names, units = [], []

    event_values = _merge_event_values(parsed_events, anchor)
    return eeg_data, srate, channel_names, units, event_values


def load_physio(filename_prefix):
    """Load a single physio file: filename_prefix -> (eeg_data, srate, channel_names,
    units), matching the other datatype loaders' interface. Batch loads of several
    heterogeneous files should call load_physio_batch directly."""
    eeg_data, srate, channel_names, units, _ = load_physio_batch([f"{filename_prefix}.tsv.gz"])
    return eeg_data, srate, channel_names, units
