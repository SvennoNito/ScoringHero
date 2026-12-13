"""Physiological signal (.tsv.gz) parsing and batch assembly.

Pure, Qt-free module: parses one physio file (tsv.gz data + its sidecar JSON) as either
a Signal (a sampling-rate key is found) or an Event file (no recognized rate key, but an
`onset` + one categorical column), and assembles a batch of heterogeneous physio files
into one recording. Signal files are aligned on their shared absolute unix_timestamp
column, resampled to the batch's highest native rate, and zero-padded to the batch's
longest resulting channel; Event files contribute onset times (seconds, relative to the
same shared anchor) for every distinct value found in their categorical column.

A .tsv.gz file with no sidecar JSON at all is genuinely ambiguous (classify_physio_file
returns "unknown" for it); resolving that ambiguity means asking the user, which needs
Qt and so doesn't belong in this module. load_physio_batch_with_resolutions lets a
Qt-aware caller supply the answer per file (see eeg.physio_intake and
eeg.load_wrapper).
"""

import gzip
import io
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


def _column_unit(sidecar, column):
    """Unit declared for `column` in its own per-column sidecar entry (BIDS-style:
    sidecar[column] == {"Description": ..., "Units": ...}, the shape real Empatica/BIDS
    sidecars use). Empty string if the column or its Units key is absent."""
    entry = sidecar.get(column)
    return entry.get("Units", "") if isinstance(entry, dict) else ""


def _column_scale(column, sidecar):
    """Seconds-per-unit factor for an absolute-clock column (unix_timestamp or onset)
    from that column's own sidecar entry's Units key (defaults to seconds if
    unspecified)."""
    unit = _column_unit(sidecar, column)
    if not unit:
        return 1.0
    normalized = _normalize_key(unit)
    if normalized not in _TIME_UNIT_TO_SECONDS:
        raise ValueError(f"Unrecognized {column} unit: {unit!r}")
    return _TIME_UNIT_TO_SECONDS[normalized]


def _is_event_columns(columns):
    """An Event sidecar declares exactly `onset` + one categorical column."""
    return len(columns) == 2 and columns[0] == ONSET_COLUMN


class ParsedPhysioFile:
    """One parsed Signal .tsv.gz + sidecar JSON: channel names/units/native rate, the
    absolute timestamp of its first sample in seconds (all the batch alignment needs;
    the rest of the timestamp column is never converted), and per-channel data
    (n_channels x n_samples)."""

    def __init__(self, filename, channel_names, units, srate, start_time, data):
        self.filename = filename
        self.channel_names = channel_names
        self.units = units
        self.srate = srate
        self.start_time = start_time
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

# add_physio_batch_with_resolutions's result when the incoming batch's resulting length
# is strictly longer than the open recording's own (a Qt-aware caller must ask the user
# to truncate or extend; see ticket #114): the two already-aligned arrays at
# target_srate (resampled_existing: the open recording at its own sample 0;
# new_data: the incoming batch, not yet cut or padded to fit) plus everything else the
# resolved 5-tuple carries, and both resulting sample counts for the message/dialog.
LengthMismatch = namedtuple(
    "LengthMismatch",
    "resampled_existing new_data target_srate new_channel_names new_units event_values "
    "existing_length new_length",
)

def _sidecar_path(tsv_gz_path):
    if tsv_gz_path.lower().endswith(".tsv.gz"):
        return tsv_gz_path[: -len(".tsv.gz")] + ".json"
    return os.path.splitext(tsv_gz_path)[0] + ".json"


def filename_stem(tsv_gz_path):
    """Basename of a .tsv.gz path with the extension stripped (used to default a
    sidecar-less Signal file's channel name(s))."""
    name = os.path.basename(tsv_gz_path)
    if name.lower().endswith(".tsv.gz"):
        return name[: -len(".tsv.gz")]
    return os.path.splitext(name)[0]


def _parse_sidecar_json(tsv_gz_path, sidecar_path):
    """Read+validate a sidecar JSON file that is known to exist. Raises ValueError with
    a clear message if it's unparseable or not a JSON object."""
    try:
        with open(sidecar_path, "r", encoding="utf-8") as f:
            sidecar = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        raise ValueError(f"Could not parse sidecar JSON '{os.path.basename(sidecar_path)}': {e}") from e
    if not isinstance(sidecar, dict):
        raise ValueError(f"Sidecar JSON '{os.path.basename(sidecar_path)}' is not a JSON object")
    return sidecar


def _read_sidecar_if_exists(tsv_gz_path):
    """Read and validate the sidecar JSON next to a .tsv.gz file. Returns None if no
    sidecar file exists at all (the genuinely ambiguous case); raises ValueError with a
    clear message if one exists but is unparseable or not a JSON object."""
    sidecar_path = _sidecar_path(tsv_gz_path)
    if not os.path.exists(sidecar_path):
        return None
    return _parse_sidecar_json(tsv_gz_path, sidecar_path)


def _read_sidecar(tsv_gz_path):
    """Read and validate the sidecar JSON next to a .tsv.gz file. Raises ValueError with
    a clear message on a missing, unparseable, or non-object sidecar."""
    sidecar = _read_sidecar_if_exists(tsv_gz_path)
    if sidecar is None:
        name = os.path.basename(tsv_gz_path)
        sidecar_path = _sidecar_path(tsv_gz_path)
        raise ValueError(
            f"Missing sidecar JSON for '{name}' (expected '{os.path.basename(sidecar_path)}')"
        )
    return sidecar


def classify_physio_file(tsv_gz_path):
    """Return "signal" or "event" for a .tsv.gz file from its sidecar JSON: a recognized
    sampling-rate key makes it a Signal; no rate key but an `onset` + one categorical
    column makes it an Event. Returns "unknown" if there's no sidecar JSON at all (the
    caller must resolve this, e.g. by asking the user). Raises ValueError if a sidecar
    exists but is unparseable, or recognizes neither shape."""
    sidecar = _read_sidecar_if_exists(tsv_gz_path)
    if sidecar is None:
        return "unknown"
    try:
        find_sampling_rate(sidecar)
        return "signal"
    except ValueError:
        columns = sidecar.get("Columns")
        if columns and _is_event_columns(columns):
            return "event"
        raise


def peek_column_count(tsv_gz_path):
    """Number of tab-separated columns in a .tsv.gz file's first data row, read without
    any sidecar (used to default a sidecar-less Signal file's channel count)."""
    name = os.path.basename(tsv_gz_path)
    try:
        with gzip.open(tsv_gz_path, "rt") as f:
            for line in f:
                if line.strip():
                    return len(line.rstrip("\n").split("\t"))
    except OSError as e:
        raise ValueError(f"Could not read '{name}': {e}") from e
    raise ValueError(f"'{name}' has no data rows")


def default_signal_overrides(tsv_gz_path):
    """Default (n_channels, channel_names) for a sidecar-less Signal file: channel count
    is the file's own column count minus the timestamp column; names are the filename
    stem for one channel, or stem_1.._N for N channels."""
    n_channels = peek_column_count(tsv_gz_path) - 1
    stem = filename_stem(tsv_gz_path)
    if n_channels <= 1:
        return n_channels, [stem]
    return n_channels, [f"{stem}_{i}" for i in range(1, n_channels + 1)]


def _is_header_row(cells):
    """A row is a header, not data, if its first cell (the numeric timestamp column,
    unix_timestamp or onset) isn't a plain number (BIDS physio .tsv.gz files have no
    header row by convention, but real-world exports sometimes repeat the sidecar's
    `Columns` names as a first line; tolerate that). Only the first cell is checked:
    an Event file's second column is categorical text by design, never numeric."""
    try:
        float(cells[0])
        return False
    except (ValueError, IndexError):
        return True


def _read_signal_rows(tsv_gz_path, n_columns):
    """Read a Signal .tsv.gz file's tab-separated numeric rows, skipping a leading
    header row if present. Returns (first_timestamp, data) with data as
    (n_columns - 1) x n_rows: only the signal columns are converted, since alignment
    needs the timestamp column's first value only. Raises ValueError with a clear
    message if the file can't be read or its column count doesn't match `n_columns`."""
    name = os.path.basename(tsv_gz_path)
    try:
        with gzip.open(tsv_gz_path, "rb") as f:
            buffer = f.read()
    except OSError as e:
        raise ValueError(f"Could not read '{name}': {e}") from e

    body = buffer.lstrip(b"\r\n")
    first_line, _, rest = body.partition(b"\n")
    cells = first_line.decode().rstrip("\r").split("\t")
    if _is_header_row(cells):
        body = rest.lstrip(b"\r\n")
        first_line, _, _ = body.partition(b"\n")
        cells = first_line.decode().rstrip("\r").split("\t")
    if not first_line.strip():
        raise ValueError(f"'{name}' has no data rows")
    if len(cells) != n_columns:
        raise ValueError(f"'{name}' has {len(cells)} columns, but expected {n_columns}")

    data = np.loadtxt(io.BytesIO(body), delimiter="\t", usecols=range(1, n_columns), ndmin=2)
    return float(cells[0]), np.ascontiguousarray(data.T)


def _read_text_rows(tsv_gz_path):
    """Read a .tsv.gz file's lines as tab-split string rows (used for Event files,
    whose second column is categorical, not numeric), skipping a leading header row
    if present."""
    name = os.path.basename(tsv_gz_path)
    try:
        with gzip.open(tsv_gz_path, "rt") as f:
            rows = [line.rstrip("\n").split("\t") for line in f if line.strip()]
    except OSError as e:
        raise ValueError(f"Could not read '{name}': {e}") from e
    if rows and _is_header_row(rows[0]):
        rows = rows[1:]
    return rows


def parse_physio_file(tsv_gz_path, srate=None, channel_names=None):
    """Parse one Signal .tsv.gz file into a ParsedPhysioFile.

    With no overrides, reads the sidecar .json next to it (raising ValueError with a
    clear message on a missing, unparseable, or unrecognized sidecar, or a column-count
    mismatch between the sidecar and the data). If `srate` and `channel_names` are both
    given, the sidecar is skipped entirely: used for a file with no sidecar JSON, where
    the user supplied these directly (channel units are then unknown/empty, and the
    timestamp column is assumed already in seconds, matching _column_scale's
    no-Units-declared default).
    """
    if srate is not None and channel_names is not None:
        channel_names = list(channel_names)
        start_time, data = _read_signal_rows(tsv_gz_path, len(channel_names) + 1)
        channel_units = [""] * len(channel_names)
        return ParsedPhysioFile(tsv_gz_path, channel_names, channel_units, srate, start_time, data)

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
    channel_units = [_column_unit(sidecar, name_) for name_ in channel_names]

    start_time, data = _read_signal_rows(tsv_gz_path, len(columns))
    start_time *= _column_scale(TIMESTAMP_COLUMN, sidecar)

    return ParsedPhysioFile(tsv_gz_path, channel_names, channel_units, srate, start_time, data)


def parse_physio_events_file(tsv_gz_path):
    """Parse one Event .tsv.gz file and its sidecar .json into a ParsedPhysioEvents:
    absolute onset timestamps in seconds and the categorical value at each onset.

    Raises ValueError with a clear message on a missing/unparseable sidecar, a sidecar
    that isn't the recognized Event shape, or a column-count mismatch with the data.
    """
    sidecar_path = _sidecar_path(tsv_gz_path)
    sidecar = _read_sidecar(tsv_gz_path)

    columns = sidecar.get("Columns")
    if not columns or not _is_event_columns(columns):
        raise ValueError(
            f"Sidecar JSON '{os.path.basename(sidecar_path)}' is not a recognized Event "
            f"shape (expected 'Columns': ['{ONSET_COLUMN}', <categorical column>])"
        )
    levels = {str(k): v for k, v in (sidecar.get("Levels", {}) or {}).items()}

    rows = _read_text_rows(tsv_gz_path)
    name = os.path.basename(tsv_gz_path)
    for row in rows:
        if len(row) != len(columns):
            raise ValueError(
                f"'{name}' has {len(row)} columns, but sidecar declares {len(columns)}"
            )

    scale = _column_scale(ONSET_COLUMN, sidecar)
    timestamps = np.array([float(row[0]) for row in rows], dtype=float) * scale
    values = [row[1] for row in rows]

    return ParsedPhysioEvents(tsv_gz_path, timestamps, values, levels)


def parse_physio_events_file_no_sidecar(tsv_gz_path):
    """Parse a .tsv.gz file with no sidecar JSON as an Event file: exactly two columns
    (onset, categorical value), onset assumed already in seconds (no Units declaration
    available, matching _column_scale's default), and no Levels descriptions (every
    value's default label falls back to the raw value, via _merge_event_values)."""
    name = os.path.basename(tsv_gz_path)
    rows = _read_text_rows(tsv_gz_path)
    for row in rows:
        if len(row) != 2:
            raise ValueError(f"'{name}' has {len(row)} columns, but expected 2 (onset, value)")

    timestamps = np.array([float(row[0]) for row in rows], dtype=float)
    values = [row[1] for row in rows]
    return ParsedPhysioEvents(tsv_gz_path, timestamps, values, {})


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


def _align_physio_batch(parsed_signal, parsed_events, srate=None):
    """Align already-parsed Signal/Event files into one recording: each Signal file is
    resampled to `srate` (the batch's own highest native rate if srate is None, matching
    load_physio_batch's behavior), aligned on the shared absolute unix_timestamp/onset
    column (the earliest timestamp across the whole batch, Signal and Event files
    alike, lands at sample 0 / time 0), and zero-padded to the batch's longest
    resulting channel. Returns (eeg_data, srate, channel_names, units, event_values),
    matching load_physio_batch's return shape. A caller appending onto an
    already-open recording (see add_physio_batch_with_resolutions) passes an explicit
    `srate` so every Signal file lands on the same rate as the open recording."""
    anchor = min([p.start_time for p in parsed_signal] + [p.timestamps[0] for p in parsed_events])

    if parsed_signal:
        target_srate = srate if srate is not None else int(round(max(p.srate for p in parsed_signal)))
        aligned = []
        for p in parsed_signal:
            data = resample_to_rate(p.data, p.srate, target_srate)
            offset = int(round((p.start_time - anchor) * target_srate))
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
        srate = target_srate
    else:
        srate = None
        eeg_data = np.zeros((0, 0))
        channel_names, units = [], []

    event_values = _merge_event_values(parsed_events, anchor)
    return eeg_data, srate, channel_names, units, event_values


def _parse_physio_filenames(filenames, resolutions):
    """Classify and parse every filename into (parsed_signal, parsed_events):
    `resolutions` resolves ambiguity for sidecar-less files (classify_physio_file
    returns "unknown" for these), mapping such a filename to the tuple
    ("signal", srate, channel_names) or ("event",) -- eeg.physio_intake's
    SignalResolution/EventResolution name those fields. Every other filename is
    classified and parsed from its sidecar. Raises ValueError if a sidecar-less
    filename has no entry in `resolutions`."""
    if not filenames:
        raise ValueError("No physio files to load")

    parsed_signal = []
    parsed_events = []
    for f in filenames:
        resolution = resolutions.get(f)
        if resolution is not None:
            kind = resolution[0]
            if kind == "signal":
                _, srate, channel_names = resolution
                parsed_signal.append(parse_physio_file(f, srate=srate, channel_names=channel_names))
            elif kind == "event":
                parsed_events.append(parse_physio_events_file_no_sidecar(f))
            else:
                raise ValueError(f"Unrecognized resolution kind for '{os.path.basename(f)}': {kind!r}")
            continue

        kind = classify_physio_file(f)
        if kind == "signal":
            parsed_signal.append(parse_physio_file(f))
        elif kind == "event":
            parsed_events.append(parse_physio_events_file(f))
        else:
            raise ValueError(
                f"'{os.path.basename(f)}' has no sidecar JSON and no resolution was supplied"
            )

    return parsed_signal, parsed_events


def load_physio_batch_with_resolutions(filenames, resolutions):
    """Like load_physio_batch, but `resolutions` resolves ambiguity for sidecar-less
    files (classify_physio_file returns "unknown" for these): a dict mapping such a
    filename to ("signal", srate, channel_names) or ("event",). Every other filename is
    classified and parsed from its sidecar exactly as load_physio_batch does. Raises
    ValueError if a sidecar-less filename has no entry in `resolutions`.
    """
    parsed_signal, parsed_events = _parse_physio_filenames(filenames, resolutions)
    return _align_physio_batch(parsed_signal, parsed_events)


def add_physio_batch_with_resolutions(filenames, resolutions, existing_data, existing_srate):
    """Like load_physio_batch_with_resolutions, but appends the batch onto an
    already-open recording (existing_data: channels x samples; existing_srate: its
    current rate) instead of building a new recording. Unlike
    load_physio_batch_with_resolutions, a batch with no Signal file (Event-only) is
    accepted: existing_data/existing_srate pass through untouched and only
    event_values is populated.

    Rate reconciliation: whichever of existing_srate and the incoming batch's own
    highest native rate is lower gets resampled up to match the higher (target_srate).
    The incoming batch is aligned exactly as _align_physio_batch always aligns a batch
    (on its own shared timestamp anchor); the result is then glued onto existing_data
    from the open recording's own sample 0, with no shift.

    A resulting length mismatch is handled by whichever is shorter: the incoming batch
    being shorter than the open recording is zero-padded at the end to fit (silently,
    consistent with _align_physio_batch's own intra-batch zero-padding); the incoming
    batch being longer can't be silently resolved (truncating the batch or extending the
    recording are both legitimate and the recording's Scoring/Events would need to grow
    for the latter), so a LengthMismatch is returned instead of combined_eeg_data for a
    Qt-aware caller to ask the user and finish the append (see ticket #114).

    Returns (combined_eeg_data, target_srate, new_channel_names, new_units,
    event_values); new_channel_names/new_units are empty for an Event-only batch. Returns
    a LengthMismatch instead if the incoming batch resolves to more samples at
    target_srate than existing_data does.
    """
    parsed_signal, parsed_events = _parse_physio_filenames(filenames, resolutions)

    if not parsed_signal:
        _, _, _, _, event_values = _align_physio_batch(parsed_signal, parsed_events)
        return existing_data, existing_srate, [], [], event_values

    incoming_native_max = int(round(max(p.srate for p in parsed_signal)))
    target_srate = max(existing_srate, incoming_native_max)
    resampled_existing = resample_to_rate(existing_data, existing_srate, target_srate)

    new_data, _, new_channel_names, new_units, event_values = _align_physio_batch(
        parsed_signal, parsed_events, srate=target_srate
    )

    existing_length = resampled_existing.shape[1]
    new_length = new_data.shape[1]

    if new_length > existing_length:
        return LengthMismatch(
            resampled_existing, new_data, target_srate, new_channel_names, new_units,
            event_values, existing_length, new_length,
        )
    if new_length < existing_length:
        new_data = np.pad(new_data, ((0, 0), (0, existing_length - new_length)), mode="constant")

    combined_data = np.vstack([resampled_existing, new_data])
    return combined_data, target_srate, new_channel_names, new_units, event_values


def load_physio_batch(filenames):
    """Parse and align a batch of physio .tsv.gz files into one recording.

    Each Signal file is resampled to the batch's highest native rate, aligned on the
    shared absolute unix_timestamp/onset column (the earliest timestamp across the whole
    batch, Signal and Event files alike, lands at sample 0 / time 0), and zero-padded to
    the batch's longest resulting channel. Returns (eeg_data, srate, channel_names,
    units, event_values): eeg_data/srate/channel_names/units are empty/None if the batch
    has no Signal file; event_values is the batch's merged EventValue list (empty if the
    batch has no Event file). Signal/Event classification and slot assignment for the
    Event values are the caller's job. Raises ValueError if any file has no sidecar JSON
    at all (see load_physio_batch_with_resolutions for resolving that ambiguity).
    """
    return load_physio_batch_with_resolutions(filenames, {})


def load_physio(filename_prefix):
    """Load a single physio file: filename_prefix -> (eeg_data, srate, channel_names,
    units), matching the other datatype loaders' interface. Batch loads of several
    heterogeneous files should call load_physio_batch directly."""
    eeg_data, srate, channel_names, units, _ = load_physio_batch([f"{filename_prefix}.tsv.gz"])
    return eeg_data, srate, channel_names, units
