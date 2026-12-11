import numpy as np

from .edf_header import calibrate, read_header, sample_span
from .resample import resample_to_rate
from .units import TO_UV


def to_common_rate(raw_signals, rates, units, scale_to_uv=False):
    """Bring signals to the highest native rate, zero-pad to equal length, optionally
    convert voltage units to uV (units is updated in place). Returns (eeg_data, srate).

    The result is filled in place, so no signal is copied more than once."""
    srate = int(round(max(rates)))
    signals = []
    for i, (data, rate) in enumerate(zip(raw_signals, rates)):
        data = np.asarray(data)
        if data.dtype.kind != "f":
            data = data.astype(float)
        data = resample_to_rate(data, rate, srate)
        if scale_to_uv and units[i] in TO_UV:
            data = data * np.asarray(TO_UV[units[i]], dtype=data.dtype)
            units[i] = 'uV'
        signals.append(data)

    max_len = max(len(s) for s in signals)
    dtype = np.result_type(*[s.dtype for s in signals])
    eeg_data = np.zeros((len(signals), max_len), dtype=dtype)
    for row, data in zip(eeg_data, signals):
        row[:len(data)] = data
    return eeg_data, srate


def load_edf(filename_prefix, scale_to_uv=False):
    """Return (eeg_data, srate, channel_names, units) of a 16-bit EDF file.

    Read directly (one memory-mapped pass per signal, no intermediate copies).
    Annotation channels are dropped. All signals are returned at the highest native
    sampling rate (lower-rate signals are upsampled). With scale_to_uv, signals with a
    voltage unit (V, mV, uV) are converted to uV; other units are left untouched.
    """
    path = f"{filename_prefix}.edf"
    header = read_header(path, bytes_per_sample=2)
    record_samples = int(header.n_samples.sum())
    raw = np.memmap(path, "<i2", "r", offset=header.header_bytes,
                    shape=(header.n_records, record_samples))

    signals, rates, units = [], [], []
    for i in header.keep:
        first, last = sample_span(header, i)
        signals.append(calibrate(raw[:, first:last], header, i).reshape(-1))
        rates.append(header.n_samples[i] / header.record_s)
        units.append(header.units[i])

    eeg_data, srate = to_common_rate(signals, rates, units, scale_to_uv)
    return eeg_data, srate, [header.labels[i] for i in header.keep], units
