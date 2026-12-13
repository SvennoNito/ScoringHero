import os
import numpy as np
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
# scipy costs ~1.5 s to import; load it on first filter use, not at startup.
brentq = cheby2 = sosfilt = sosfilt_zi = sosfreqz = None


def _load_scipy():
    global brentq, cheby2, sosfilt, sosfilt_zi, sosfreqz
    if sosfilt is not None:
        return
    from scipy.optimize import brentq as _brentq
    from scipy.signal import cheby2 as _cheby2, sosfilt as _sosfilt
    from scipy.signal import sosfilt_zi as _sosfilt_zi, sosfreqz as _sosfreqz

    brentq, cheby2, sosfilt_zi, sosfreqz = _brentq, _cheby2, _sosfilt_zi, _sosfreqz
    sosfilt = _sosfilt

STOPBAND_DB = 60
# Target zero-phase gain at the cutoff: -3 dB as seen on a sinusoid that goes
# through sosfiltfilt (amplitude ratio 10**(-3/20)).
_TARGET_GAIN = 10.0 ** (-3.0 / 20.0)
NOTCH_HALF_WIDTH_HZ = 1.0  # notch filter is 3 dB down at notch frequency ± this

# Threads live as long as the process: building and joining a pool costs about as
# much as filtering one channel, and filtering runs on every settings change.
_MAX_WORKERS = os.cpu_count() or 4
_POOL = ThreadPoolExecutor(max_workers=_MAX_WORKERS, thread_name_prefix="filter")
# A block must be long enough that its warm-up margins stay a small overhead.
_MIN_BLOCK = 250_000
# How many blocks are filtered at once. Filtering is memory-bound, not compute-bound:
# past this many concurrent passes over the recording the machine stops getting
# faster and starts getting slower (measured on 9 channels x 6.4 h at 125 Hz).
_TARGET_JOBS = 16


def zero_phase_gain(sos, freqs, sampling_rate):
    """Amplitude gain of sosfiltfilt (forward-backward = squared magnitude) at freqs (Hz)."""
    _load_scipy()
    _, h = sosfreqz(sos, worN=np.atleast_1d(np.asarray(freqs, dtype=float)), fs=sampling_rate)
    return np.abs(h) ** 2


def _solve(f, lo, hi):
    """Root of monotone f on [lo, hi]; if the target is unreachable, the closest end."""
    f_lo, f_hi = f(lo), f(hi)
    if f_lo * f_hi > 0:
        return lo if abs(f_lo) < abs(f_hi) else hi
    return brentq(f, lo, hi, xtol=1e-12, rtol=1e-12)


@lru_cache(maxsize=256)
def design_filter(kind, cutoff, order, sampling_rate):
    """Chebyshev Type 2 SOS (60 dB stopband) whose zero-phase response is -3 dB
    at `cutoff` Hz ("hp", "lp"), or at cutoff +/- 1 Hz and deepest at `cutoff` ("notch").

    scipy's cheby2 treats the frequency it is given as the -60 dB stopband edge,
    which puts the -3 dB point far from it (and the zero-phase pass squares the
    attenuation again). So the design frequency is searched numerically, once per
    design, until the zero-phase gain at the requested frequency is exactly -3 dB.
    The search runs on the pre-warped (tan) frequency axis, where the bilinear
    transform makes the notch's two -3 dB points symmetric about its centre.

    kind: "hp" | "lp" | "notch". Returns None for an invalid cutoff
    (<= 0 or >= Nyquist; for the notch the +/-1 Hz points must lie inside (0, Nyquist)).
    The returned array is shared (cached): do not modify it.
    """
    _load_scipy()
    fs = sampling_rate
    nyquist = fs / 2.0
    order = int(order)
    warp = lambda f: np.log(np.tan(np.pi * f / fs))        # Hz -> log pre-warped frequency
    unwarp = lambda x: fs / np.pi * np.arctan(np.exp(x))   # and back

    if kind in ("hp", "lp"):
        if not (0 < cutoff < nyquist):
            return None
        btype = "highpass" if kind == "hp" else "lowpass"

        def design(x):
            return cheby2(order, STOPBAND_DB, unwarp(x), btype=btype, fs=fs, output="sos")

        def error(x):
            return zero_phase_gain(design(x), cutoff, fs)[0] - _TARGET_GAIN

        # Stopband edge lies below the cutoff for high-pass, above it for low-pass.
        if kind == "hp":
            x = _solve(error, warp(cutoff * 1e-6), warp(cutoff))
        else:
            x = _solve(error, warp(cutoff), warp(nyquist * (1 - 1e-9)))
        return design(x)

    if kind == "notch":
        low_pt, high_pt = cutoff - NOTCH_HALF_WIDTH_HZ, cutoff + NOTCH_HALF_WIDTH_HZ
        if not (low_pt > 0 and high_pt < nyquist):
            return None
        a, b = np.tan(np.pi * low_pt / fs), np.tan(np.pi * high_pt / fs)
        centre = np.sqrt(a * b)           # geometric centre in warped units
        spread = np.sqrt(b / a) - 1.0     # stopband edges at centre / (1+s*spread) and centre * (1+s*spread)

        def design(x):
            ratio = 1.0 + np.exp(x) * spread
            edges = [fs / np.pi * np.arctan(centre / ratio), fs / np.pi * np.arctan(centre * ratio)]
            return cheby2(order, STOPBAND_DB, edges, btype="bandstop", fs=fs, output="sos")

        def error(x):
            return zero_phase_gain(design(x), low_pt, fs)[0] - _TARGET_GAIN

        # s in (0, 1): stopband edges approach the -3 dB points as s -> 1
        return design(_solve(error, np.log(1e-7), np.log(1 - 1e-9)))

    raise ValueError(f"unknown filter kind: {kind}")


@lru_cache(maxsize=256)
def _settling_length(sos_bytes, n_sections):
    """Samples after which the filter's impulse response has died out (below 1e-11 of
    its peak). A block that starts this many samples before the part it keeps carries
    no visible start-up transient, so blocks can be filtered independently."""
    sos = np.frombuffer(sos_bytes, dtype=np.float64).reshape(n_sections, 6).copy()
    length = 4096
    while length <= 1 << 22:
        impulse = np.zeros(length)
        impulse[0] = 1.0
        response = np.abs(sosfilt(sos, impulse))
        peak = response.max()
        if peak == 0.0:
            return 0
        decayed = np.flatnonzero(response > 1e-11 * peak)
        if decayed[-1] < length - 1:
            return int(decayed[-1]) + 1
        length *= 2
    return length


@lru_cache(maxsize=256)
def _initial_state(sos_bytes, n_sections):
    """sosfilt_zi for a chain, i.e. the filter state that leaves a constant signal
    unchanged; scaled by the first sample it makes a pass start without a step."""
    sos = np.frombuffer(sos_bytes, dtype=np.float64).reshape(n_sections, 6).copy()
    return sosfilt_zi(sos)


def _zero_phase(sos, zi, segment):
    """sosfiltfilt without its padding: forward then backward pass over `segment`,
    each started from the steady state of its first sample. Only sosfilt runs here,
    and sosfilt releases the GIL, so many of these run in parallel; sosfiltfilt's
    own prologue is pure numpy and would serialise the threads on the GIL."""
    forward, _ = sosfilt(sos, segment, zi=zi * segment[0])
    backward = np.ascontiguousarray(forward[::-1])
    backward, _ = sosfilt(sos, backward, zi=zi * backward[0])
    return backward[::-1]


def _odd_extended(segment, pad, at_start, at_end):
    """`segment` with sosfiltfilt's odd (point-symmetric) extension added at the ends
    that are the recording's own ends, so those keep matching sosfiltfilt exactly."""
    pieces = []
    if at_start:
        pieces.append(2 * segment[0] - segment[pad:0:-1])
    pieces.append(segment)
    if at_end:
        pieces.append(2 * segment[-1] - segment[-2:-pad - 2:-1])
    return np.concatenate(pieces) if len(pieces) > 1 else segment


def _blocks(n_samples, warm, n_channels):
    """Sample boundaries that split a channel into independently filterable blocks:
    enough of them to keep _TARGET_JOBS running over all channels together, but never
    so short that the warm-up margins (two per block) cost more than they save."""
    fits = n_samples // max(_MIN_BLOCK, 4 * warm)
    wanted = round(_TARGET_JOBS / max(1, n_channels))
    count = max(1, min(fits, wanted, _MAX_WORKERS))
    return np.linspace(0, n_samples, count + 1).astype(int)


def apply_filter(eeg_data, sampling_rate, filter_settings):
    """
    Applies Chebyshev Type 2 filters to a copy of eeg_data and returns it.
    The cutoff frequency is the -3 dB point of the zero-phase response; see design_filter.

    All active filters for each channel are merged into a single SOS chain, so the
    signal is passed over once per direction no matter how many filters are on.
    Each channel is then cut into blocks that are filtered in parallel on a shared
    thread pool (sosfilt releases the GIL). A block is filtered together with a
    warm-up margin of `_settling_length` samples on each side, which is then dropped;
    the result is the same as filtering the channel in one piece, to float32 precision
    (verified in tests/test_filter_design.py), but it uses every core instead of one.

    Parameters
    ----------
    eeg_data : np.ndarray, shape (n_channels, n_samples)
    sampling_rate : float
    filter_settings : list[dict]
        Channel settings, one per channel (row of eeg_data), read for:
        - Filter_hp_enabled (bool), Filter_hp_cutoff (float), Filter_hp_order (int)
        - Filter_lp_enabled, Filter_lp_cutoff, Filter_lp_order
        - Filter_notch_enabled, Filter_notch_cutoff, Filter_notch_order
        A filter with an invalid cutoff is skipped.

    Returns
    -------
    np.ndarray, shape (n_channels, n_samples)
        New array with filters applied; eeg_data is not modified.
    """
    _load_scipy()
    # Build one combined SOS array per channel (None if no filter active)
    channel_sos = []
    for settings in filter_settings:
        sections = []
        for kind in ("hp", "lp", "notch"):
            if settings[f"Filter_{kind}_enabled"]:
                sos = design_filter(
                    kind, float(settings[f"Filter_{kind}_cutoff"]), int(settings[f"Filter_{kind}_order"]),
                    float(sampling_rate),
                )
                if sos is not None:
                    sections.append(sos)

        channel_sos.append(np.vstack(sections) if sections else None)

    active = [i for i, sos in enumerate(channel_sos) if sos is not None]
    if not active:
        return eeg_data.copy()
    # Only the unfiltered rows are copied; the filtered ones are written over anyway.
    result = np.empty_like(eeg_data)
    passthrough = [i for i in range(len(channel_sos)) if channel_sos[i] is None]
    if passthrough:
        result[passthrough] = eeg_data[passthrough]

    n_samples = eeg_data.shape[1]
    jobs = []
    for ch_idx in active:
        sos = np.ascontiguousarray(channel_sos[ch_idx], dtype=np.float64)
        key = (sos.tobytes(), sos.shape[0])
        warm = _settling_length(*key)
        zi = _initial_state(*key)
        # sosfiltfilt's default padlen, so the recording's own ends match it exactly
        taps = 2 * sos.shape[0] + 1 - min((sos[:, 2] == 0).sum(), (sos[:, 5] == 0).sum())
        pad = 3 * taps
        edges = _blocks(n_samples, warm, len(active))
        for first, last in zip(edges[:-1], edges[1:]):
            jobs.append((ch_idx, sos, zi, warm, pad, int(first), int(last)))

    def _filter_block(job):
        ch_idx, sos, zi, warm, pad, first, last = job
        start, stop = max(0, first - warm), min(n_samples, last + warm)
        segment = eeg_data[ch_idx, start:stop].astype(np.float64)
        head = pad if start == 0 else 0
        segment = _odd_extended(segment, pad, start == 0, stop == n_samples)
        filtered = _zero_phase(sos, zi, segment)
        offset = head + first - start
        result[ch_idx, first:last] = filtered[offset: offset + last - first]

    if len(jobs) == 1:
        _filter_block(jobs[0])
    else:
        list(_POOL.map(_filter_block, jobs))

    return result
