"""The decisions a physio import makes, without Qt.

Importing a physio batch asks the user up to three things: Signal or Event for a file
with no sidecar at all, the sampling rate and channel names for such a Signal file, and
truncate-or-extend when the incoming batch is longer than the open recording. This
module works out what has to be asked and what each answer means; `eeg.load_wrapper`
owns the dialogs that ask and the threading around the heavy parsing.
"""

import os
from collections import namedtuple

import numpy as np

from .load_physio import classify_physio_file, default_signal_overrides
from .number_of_epochs import number_of_epochs

# One file the loader cannot classify on its own (no sidecar JSON at all): `name` for
# the prompt, `default_names` the channel names to offer if the user says Signal.
Question = namedtuple("Question", "path name default_names")

# What an answer to such a question means, as `load_physio`'s resolutions dict carries
# it: both keep the plain-tuple shape that module reads (resolution[0] is the kind).
SignalResolution = namedtuple("SignalResolution", "kind srate channel_names")
EventResolution = namedtuple("EventResolution", "kind")

EVENT = EventResolution("event")

# The two answers to a truncate-or-extend question (see resolve_mismatch).
TRUNCATE = "truncate"
EXTEND = "extend"


def questions(filenames):
    """The files of a batch that need a Signal-or-Event answer, in batch order."""
    asked = []
    for path in filenames:
        if classify_physio_file(path) != "unknown":
            continue
        _, default_names = default_signal_overrides(path)
        asked.append(Question(path, os.path.basename(path), default_names))
    return asked


def signal(name, srate, channel_names):
    """The resolution for a file the user called a Signal. Raises ValueError on a rate
    the loader cannot use."""
    if srate is None or srate <= 0:
        raise ValueError(f"'{name}': enter a valid positive sampling rate.")
    return SignalResolution("signal", srate, list(channel_names))


def mismatch_epochs(mismatch, epoch_length_s):
    """(epochs the open recording has, epochs the incoming batch would have): what the
    truncate-or-extend question is about."""
    return (number_of_epochs(mismatch.existing_length, mismatch.target_srate, epoch_length_s),
            number_of_epochs(mismatch.new_length, mismatch.target_srate, epoch_length_s))


def resolve_mismatch(mismatch, choice):
    """Apply the answer to a length mismatch: "truncate" cuts the incoming batch to the
    open recording's length, "extend" zero-pads the recording to the batch's length.
    Returns (result, extend_requested) in the shape a resolved batch has."""
    if choice == TRUNCATE:
        combined = np.vstack([mismatch.resampled_existing,
                              mismatch.new_data[:, : mismatch.existing_length]])
        extend_requested = False
    else:
        pad = mismatch.new_length - mismatch.existing_length
        padded = np.pad(mismatch.resampled_existing, ((0, 0), (0, pad)), mode="constant")
        combined = np.vstack([padded, mismatch.new_data])
        extend_requested = True

    result = (combined, mismatch.target_srate, mismatch.new_channel_names,
              mismatch.new_units, mismatch.event_values)
    return result, extend_requested
