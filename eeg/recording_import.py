"""Turning a file pick into a Recording, without Qt and without a main window.

The datatype loaders (eeg.load_edf, eeg.load_bdf, eeg.load_eeglab, eeg.load_r09,
eeg.load_physio) are dumb adapters: each turns one filename prefix into
(data, srate, channel_names, units). Everything above them lives here: merging a
multi-file pick into one recording, the checks such a merge has to pass (same rate,
same sample count), and the physio batch's Event values, which no other datatype has.

The result is a Recording: the whole opened recording in memory, the single value the
GUI half of loading (eeg.load_wrapper) reads its state out of. Nothing in this module
touches the main window, so an import can be run -- and tested -- without one.
"""

import os
from dataclasses import dataclass, field

import numpy as np

from .datatypes import DATATYPES
from .load_physio import load_physio_batch_with_resolutions


@dataclass(frozen=True)
class Recording:
    """One opened recording in memory: `data` is channels x samples with every signal
    at the common sampling rate `srate`, `channel_names` and `units` have one entry per
    row of `data` (in file order), and `event_values` are the EventValue markers a
    physio batch's Event files contributed (empty for every other datatype)."""

    data: np.ndarray
    srate: float
    channel_names: list
    units: list
    event_values: tuple = field(default=())

    @property
    def n_channels(self):
        return self.data.shape[0]

    @property
    def n_samples(self):
        return self.data.shape[1]


def load_single(filename_prefix, datatype):
    """Load a single file of `datatype` and return the loader's raw
    (data, srate, channel_names, units). All signals come back at the common (highest
    native) sampling rate srate."""
    return DATATYPES[datatype].load(filename_prefix)


def load_recording(filename_prefix, datatype, extra_files=None, resolutions=None):
    """The chosen file(s) as one Recording.

    `filename_prefix` is the primary file without its extension, `extra_files` the full
    paths of further files picked alongside it (merged in as extra channels, in pick
    order), and `resolutions` the per-file Signal/Event answers a physio batch needs for
    files with no sidecar JSON (see eeg.physio_intake; ignored by every other datatype).

    Raises ValueError if a physio batch holds no Signal file at all (a new recording
    needs channels and a length), or if an extra file disagrees with the primary file's
    sampling rate or sample count.
    """
    if datatype == "physio":
        return _load_physio_recording(filename_prefix, extra_files, resolutions or {})

    data, srate, channel_names, units = load_single(filename_prefix, datatype)
    recording = Recording(data, srate, list(channel_names), list(units))
    for filepath in extra_files or []:
        recording = _merged(recording, filepath, datatype)
    return recording


def _load_physio_recording(filename_prefix, extra_files, resolutions):
    """A physio batch as one Recording: the whole batch is parsed and aligned in one
    step (heterogeneous rates and Event files make per-file merging meaningless), so the
    extra files go in alongside the primary one rather than through _merged."""
    filenames = [f"{filename_prefix}.tsv.gz", *(extra_files or [])]
    data, srate, channel_names, units, event_values = load_physio_batch_with_resolutions(
        filenames, resolutions
    )
    if srate is None:
        raise ValueError(
            "The selected file(s) contain only event markers, with no signal file. "
            "A new recording needs at least one signal file to define its channels "
            "and length."
        )
    return Recording(data, srate, list(channel_names), list(units), tuple(event_values))


def _merged(recording, filepath, datatype):
    """`recording` with the channels of the file at `filepath` appended. Both files must
    hold the same number of samples at the same sampling rate: a mismatch is the user's
    pick being wrong, not something to resolve silently."""
    prefix, _ = os.path.splitext(filepath)
    data, srate, channel_names, units = load_single(prefix, datatype)
    if srate != recording.srate:
        raise ValueError(
            f"Sampling rate mismatch: primary file has {recording.srate} Hz, "
            f"but '{os.path.basename(filepath)}' has {srate} Hz."
        )
    if data.shape[1] != recording.n_samples:
        raise ValueError(
            f"Sample count mismatch: primary file has {recording.n_samples} samples, "
            f"but '{os.path.basename(filepath)}' has {data.shape[1]} samples. "
            f"All files must have the same number of samples."
        )
    return Recording(
        np.vstack([recording.data, data]),
        recording.srate,
        recording.channel_names + list(channel_names),
        recording.units + list(units),
        recording.event_values,
    )
