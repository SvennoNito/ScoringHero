"""EDF/BDF header parsing, shared by the 16-bit (EDF) and 24-bit (BDF) readers.

Both formats use the same ASCII header: 256 fixed bytes, then 256 bytes per signal,
with each field stored for every signal before the next field starts.
"""

import os
from collections import namedtuple

import numpy as np

from .units import normalize_unit

ANNOTATION_LABELS = ("EDF Annotations", "BDF Annotations")

# (byte offset within the per-signal header block, field width)
LABEL = (0, 16)
DIMENSION = (96, 8)
PHYSICAL_MIN, PHYSICAL_MAX, DIGITAL_MIN, DIGITAL_MAX = (104, 8), (112, 8), (120, 8), (128, 8)
SAMPLES_PER_RECORD = (216, 8)

# labels/units: per signal; pmin/pmax/dmin/dmax: float arrays; n_samples: samples per
# data record per signal; record_s: record duration in seconds; n_records: taken from
# the file size (recorders often leave a wrong count in the header); header_bytes:
# offset of the first data record; keep: indices of the non-annotation signals.
Header = namedtuple(
    "Header", "labels units pmin pmax dmin dmax n_samples record_s n_records header_bytes keep")


def _fields(header, field, n_sig):
    """The header field of every signal."""
    offset, width = field
    start = offset * n_sig
    return [header[start + i * width:start + (i + 1) * width].decode("ascii", "replace").strip()
            for i in range(n_sig)]


def read_header(path, bytes_per_sample):
    """Parse the header of the EDF/BDF file at `path`. Raises ValueError if it holds
    no signals besides annotation channels."""
    with open(path, "rb") as f:
        fixed = f.read(256)
        n_sig = int(fixed[252:256])
        record_s = float(fixed[244:252])
        block = f.read(256 * n_sig)

    labels = _fields(block, LABEL, n_sig)
    pmin, pmax, dmin, dmax = (np.array(_fields(block, field, n_sig), dtype=float)
                              for field in (PHYSICAL_MIN, PHYSICAL_MAX, DIGITAL_MIN, DIGITAL_MAX))
    n_samples = np.array(_fields(block, SAMPLES_PER_RECORD, n_sig), dtype=int)
    units = [normalize_unit(dim) for dim in _fields(block, DIMENSION, n_sig)]

    keep = [i for i in range(n_sig) if labels[i] not in ANNOTATION_LABELS]
    if not keep:
        raise ValueError(f"'{os.path.basename(path)}' holds no signals.")

    header_bytes = 256 * (n_sig + 1)
    record_bytes = bytes_per_sample * int(n_samples.sum())
    n_records = (os.path.getsize(path) - header_bytes) // record_bytes
    return Header(labels, units, pmin, pmax, dmin, dmax, n_samples, record_s,
                  n_records, header_bytes, keep)


def sample_span(header, signal):
    """(first, last) sample column of `signal` within one data record."""
    end = int(header.n_samples[:signal + 1].sum())
    return end - int(header.n_samples[signal]), end


def calibrate(digital, header, signal):
    """Digital samples of one signal -> physical values (float32: an EDF/BDF sample has
    at most 24 significant bits, so the 24-bit mantissa keeps every digital step)."""
    i = signal
    gain = (header.pmax[i] - header.pmin[i]) / (header.dmax[i] - header.dmin[i])
    out = digital.astype(np.float32)
    out -= np.float32(header.dmin[i])
    out *= np.float32(gain)
    out += np.float32(header.pmin[i])
    return out
