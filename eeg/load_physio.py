"""Physiological signal (.tsv.gz) parsing and batch assembly.

Pure, Qt-free module: parses one physio file (tsv.gz data + its sidecar JSON) and
assembles a batch of heterogeneous physio files into one recording, aligning them on
their shared absolute unix_timestamp column, resampling to the batch's highest native
rate, and zero-padding to the batch's longest resulting channel.
"""

import gzip
import json
import os

import numpy as np

from .resample import resample_to_rate

TIMESTAMP_COLUMN = "unix_timestamp"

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


def _timestamp_scale(units):
    """Seconds-per-unit factor for the unix_timestamp column from the sidecar's
    Units mapping (defaults to seconds if unspecified)."""
    if not units:
        return 1.0
    for key, value in units.items():
        if _normalize_key(key) == _normalize_key(TIMESTAMP_COLUMN):
            normalized = _normalize_key(value)
            if normalized not in _TIME_UNIT_TO_SECONDS:
                raise ValueError(f"Unrecognized unix_timestamp unit: {value!r}")
            return _TIME_UNIT_TO_SECONDS[normalized]
    return 1.0


class ParsedPhysioFile:
    """One parsed .tsv.gz + sidecar JSON: channel names/units/native rate, absolute
    timestamps in seconds, and per-channel data (n_channels x n_samples)."""

    def __init__(self, filename, channel_names, units, srate, timestamps, data):
        self.filename = filename
        self.channel_names = channel_names
        self.units = units
        self.srate = srate
        self.timestamps = timestamps
        self.data = data


def _sidecar_path(tsv_gz_path):
    if tsv_gz_path.lower().endswith(".tsv.gz"):
        return tsv_gz_path[: -len(".tsv.gz")] + ".json"
    return os.path.splitext(tsv_gz_path)[0] + ".json"


def parse_physio_file(tsv_gz_path):
    """Parse one physio .tsv.gz file and its sidecar .json into a ParsedPhysioFile.

    Raises ValueError with a clear message on a missing, unparseable, or unrecognized
    sidecar, or a column-count mismatch between the sidecar and the data.
    """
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

    scale = _timestamp_scale(units_map)
    timestamps = raw[:, 0] * scale
    data = np.ascontiguousarray(raw[:, 1:].T)

    return ParsedPhysioFile(tsv_gz_path, channel_names, channel_units, srate, timestamps, data)


def load_physio_batch(filenames):
    """Parse and align a batch of physio .tsv.gz files into one recording.

    Each file is resampled to the batch's highest native rate, aligned on the shared
    absolute unix_timestamp column (the earliest timestamp across the batch lands at
    sample 0), and zero-padded to the batch's longest resulting channel. Returns
    (eeg_data, srate, channel_names, units).
    """
    if not filenames:
        raise ValueError("No physio files to load")

    parsed = [parse_physio_file(f) for f in filenames]
    srate = int(round(max(p.srate for p in parsed)))
    anchor = min(p.timestamps[0] for p in parsed)

    aligned = []
    for p in parsed:
        data = resample_to_rate(p.data, p.srate, srate)
        offset = int(round((p.timestamps[0] - anchor) * srate))
        if offset > 0:
            data = np.pad(data, ((0, 0), (offset, 0)), mode="constant")
        aligned.append(data)

    max_len = max(d.shape[1] for d in aligned)
    channels = []
    channel_names = []
    units = []
    for p, data in zip(parsed, aligned):
        if data.shape[1] < max_len:
            data = np.pad(data, ((0, 0), (0, max_len - data.shape[1])), mode="constant")
        channels.append(data)
        channel_names.extend(p.channel_names)
        units.extend(p.units)

    eeg_data = np.vstack(channels)
    return eeg_data, srate, channel_names, units


def load_physio(filename_prefix):
    """Load a single physio file: filename_prefix -> (eeg_data, srate, channel_names,
    units), matching the other datatype loaders' interface. Batch loads of several
    heterogeneous files should call load_physio_batch directly."""
    return load_physio_batch([f"{filename_prefix}.tsv.gz"])
