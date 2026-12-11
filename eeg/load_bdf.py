import numpy as np

from .edf_header import calibrate, read_header, sample_span
from .load_edf import to_common_rate


def _decode_24bit(raw):
    """Little-endian 24-bit two's complement samples (..., 3) -> int32 array."""
    b = raw.astype(np.int32)
    digital = b[..., 0] | (b[..., 1] << 8) | (b[..., 2] << 16)
    digital[digital >= 1 << 23] -= 1 << 24
    return digital


def load_bdf(filename_prefix):
    """Return (eeg_data, srate, channel_names, units) of a BioSemi 24-bit BDF file.

    Read directly (edfio decodes 16-bit EDF only). The record count is taken from the
    file size, since recorders often leave a wrong count in the header. Annotation
    channels are dropped; other signals are brought to the highest native rate.
    """
    path = f"{filename_prefix}.bdf"
    with open(path, "rb") as f:
        magic = f.read(8)
    if magic[0] != 0xFF or magic[1:8] != b"BIOSEMI":
        raise ValueError("Not a BDF file (missing BIOSEMI header).")

    header = read_header(path, bytes_per_sample=3)
    record_samples = int(header.n_samples.sum())
    raw = np.memmap(path, np.uint8, "r", offset=header.header_bytes,
                    shape=(header.n_records, record_samples, 3))

    signals, rates, units = [], [], []
    for i in header.keep:
        first, last = sample_span(header, i)
        digital = _decode_24bit(raw[:, first:last])
        signals.append(calibrate(digital, header, i).reshape(-1))
        rates.append(header.n_samples[i] / header.record_s)
        units.append(header.units[i])

    eeg_data, srate = to_common_rate(signals, rates, units)
    return eeg_data, srate, [header.labels[i] for i in header.keep], units
