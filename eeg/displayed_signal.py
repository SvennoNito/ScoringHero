"""Displayed signal: owns the displayed signal of the primary recording and of the
overlay signal (ui.eeg_data_display, ui.eeg_data_display_ref, rows in channel-list
order) and the analysis data derived from it (spectrogram + SWA, wavelet
normalisation, epoch periodograms, wavelet power cache).

Two entries:
- settings_changed(ui, callback=None): call after anything the displayed signal or
  the analysis data depend on may have changed (channel settings, filters, adding,
  deleting or moving channels, analysis-relevant general settings, loading or
  removing the overlay signal, switching the analysis source, opening a recording).
  Works out the minimum work, does it (under the busy indicator if rows are built
  or analysis parts other than the instant wavelet cache reset are recomputed),
  redraws, saves the configuration, then calls callback.
- channel_renamed(ui, old_name, new_name): instant rename; rebuilds nothing.

Raw data (ui.eeg_data, ui.eeg_data_ref) stays as loaded, in file order; each
displayed row is built from the raw row at the channel's Signal_index.
"""

from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from cache.disk_cache import read_cache, write_cache
from config.channel_settings import displayed_signal_inputs, rename_channel
from config.write_configuration import save_configuration
from filter.apply_filter import apply_filter
from signal_processing.compute_epoch_periodogram import (
    compute_epoch_periodogram,
    precompute_all_epoch_periodograms,
)
from signal_processing.compute_spectogram import compute_spectogram
from signal_processing.compute_slope import compute_slope
from signal_processing.freqs_of_interest import freqs_of_interest
from signal_processing.spectogram_to_ui import spectogram_to_ui
from utilities.busy_indicator import run_busy
from utilities.channel_index import rebuild_channel_index
from utilities.overlay_state import get_active_analysis_data
from utilities.redraw_gui import redraw_gui, redraw_parts

# Analysis parts in dependency order: the wavelet normalisation reuses the spectrogram when both show the same channel
PARTS = ("spectrogram", "wavelet_normalisation", "epoch_periodograms", "wavelet_cache")
# Parts whose recompute is instant (clearing a cache): no busy indicator, no full redraw
INSTANT_PARTS = ("wavelet_cache",)
# How many results per analysis part stay in RAM: enough to flip between a couple of
# channels or settings and get every earlier one back for free.
_PART_CACHE_ENTRIES = 6
# Upper bound on the cached displayed rows: two displayed signals' worth, so that
# switching every channel's filter and switching it back is still free, but never
# more than this on a long high-density recording.
_ROW_CACHE_BYTES = 1 << 30
# Analysis parts that do not depend on each other are computed at the same time.
_POOL = ThreadPoolExecutor(max_workers=len(PARTS), thread_name_prefix="analysis")

# What the displayed rows and analysis parts were last built from:
# order: channel names in row order; rows / overlay_rows: per channel name, the
# inputs its primary / overlay row was built from; overlay_signal: the overlay raw
# array the overlay rows (and overlay-analysed parts) were built from, None without
# one; parts: per part, its inputs.
State = namedtuple("State", "order rows overlay_rows overlay_signal parts")
EMPTY = State((), {}, {}, None, {})

# rows / overlay_rows: per channel (new row order) the stored row to keep, or None
# to build it (overlay_rows is None without an overlay signal); stored rows not
# listed are dropped. restore / compute: analysis parts to take from a cache (RAM
# or disk) / to recompute; write: parts to write to the disk cache. state: the stored
# state once the plan is carried out.
Plan = namedtuple("Plan", "rows overlay_rows restore compute write state")


def _part_inputs(rows, general, source):
    """Inputs of each analysis part. A missing analysis channel means the first."""
    first = next(iter(rows.values()), None)

    def channel(key):
        return rows.get(general.get(key), first)

    epoching = (general["Sampling_rate_hz"], general["Epoch_length_s"], tuple(general["Extension_epoch_s"]))
    wavelet_limits = tuple(general.get("Wavelet_frequency_limits_hz", (0.25, 45)))
    return {
        "spectrogram": (channel("Channel_for_spectogram"), epoching, source),
        "wavelet_normalisation": (channel("Wavelet_channel"), epoching, source, wavelet_limits),
        "epoch_periodograms": (channel("Periodogram_channel"), epoching, source),
        "wavelet_cache": (channel("Wavelet_channel"), epoching, wavelet_limits, source,
                          general.get("Wavelet_frequency_scale"), general.get("Wavelet_display_mode")),
    }


def plan(state, channels, general, overlay_signal, analyse_overlay, cached):
    """What to drop, reorder, build, restore or recompute to bring the stored state
    to the current channel list and general settings.

    overlay_signal: the loaded overlay raw array, None without one; told apart from
    the stored one by identity.
    analyse_overlay: the analysis parts are computed from the overlay signal.
    cached: per analysis part, the inputs of every result held in its cache."""
    srate = general["Sampling_rate_hz"]
    rows = {name: (inputs, srate) for name, inputs in displayed_signal_inputs(channels).items()}
    order = tuple(c["Channel_name"] for c in channels)
    position = {name: i for i, name in enumerate(state.order)}

    def kept(stored, current):
        return [position[n] if n in stored and stored[n] == current[n] else None for n in order]

    same_overlay = overlay_signal is state.overlay_signal
    source = "overlay" if analyse_overlay and overlay_signal is not None else "original"
    parts = _part_inputs(rows, general, source)
    stale = [part for part in PARTS
             if state.parts.get(part) != parts[part] or (source == "overlay" and not same_overlay)]
    restore = tuple(part for part in stale if part in _PART_DATA and parts[part] in cached.get(part, ()))
    compute = tuple(part for part in stale if part not in restore)
    write = tuple(part for part in compute if part in _PART_DATA) if source == "original" else ()
    return Plan(
        kept(state.rows, rows),
        None if overlay_signal is None else kept(state.overlay_rows if same_overlay else {}, rows),
        restore, compute, write,
        State(order, rows, {} if overlay_signal is None else rows, overlay_signal, parts),
    )


def _part_label(part):
    """Busy indicator text while part computes."""
    return "Computing spectrogram…" if part == "spectrogram" else "Computing…"


def busy_label(p):
    """Busy indicator text for the first real step plan p runs; None when it holds
    no real work (no row to build, only instant parts to recompute). _execute
    reports the text again, correctly, as each later step starts."""
    if None in p.rows or (p.overlay_rows is not None and None in p.overlay_rows):
        return "Filtering…"
    real = [part for part in p.compute if part not in INSTANT_PARTS]
    return _part_label(real[0]) if real else None


def renamed(state, old_name, new_name):
    """state with channel old_name re-keyed to new_name; its inputs are name-free."""
    def rekey(stored):
        return {new_name if n == old_name else n: v for n, v in stored.items()}

    return state._replace(
        order=tuple(new_name if n == old_name else n for n in state.order),
        rows=rekey(state.rows),
        overlay_rows=rekey(state.overlay_rows),
    )


def build_rows(raw, channels, positions, srate):
    """Displayed rows of channels[positions] from raw (file signals x samples): the
    raw row at the channel's Signal_index minus the raw row at its reference's
    Signal_index, then filtered, then polarity-flipped."""
    signal_index = {c["Channel_name"]: c["Signal_index"] for c in channels}
    selected = [channels[i] for i in positions]
    rows = np.empty((len(selected), raw.shape[1]), dtype=raw.dtype)
    for row, channel in zip(rows, selected):
        reference = signal_index.get(channel["Re_reference"])
        if reference is None:
            row[:] = raw[channel["Signal_index"]]
        else:
            np.subtract(raw[channel["Signal_index"]], raw[reference], out=row)
    if any(c[f"Filter_{kind}_enabled"] for c in selected for kind in ("hp", "lp", "notch")):
        rows = apply_filter(rows, srate, selected)
    for row, channel in zip(rows, selected):
        if channel["Flip_polarity"]:
            np.negative(row, out=row)
    return rows


def _assembled(displayed, keep, raw, channels, srate, cache=None, inputs=None):
    """Displayed rows in the new order: kept rows from displayed, rows found in
    `cache` (per row inputs) taken from there, the rest built and cached: putting a
    filter back the way it was is then free instead of a second filtering pass."""
    build = [i for i, old in enumerate(keep) if old is None]
    if not build and keep == list(range(len(displayed))):
        return displayed
    # Every kept row stays where it is: the rebuilt rows can be written straight into
    # the array on screen, instead of copying the whole displayed signal into a new one.
    in_place = (displayed is not None and displayed.shape == (len(keep), raw.shape[1])
                and all(old is None or old == i for i, old in enumerate(keep)))
    if in_place:
        result = displayed
    else:
        result = np.empty((len(keep), raw.shape[1]), dtype=raw.dtype)
        kept = [i for i, old in enumerate(keep) if old is not None]
        if kept:
            result[kept] = displayed[[keep[i] for i in kept]]
    if cache is not None:
        found = [i for i in build if inputs[i] in cache]
        for i in found:
            result[i] = cache[inputs[i]]
        build = [i for i in build if i not in set(found)]
    if build:
        result[build] = build_rows(raw, channels, build, srate)
        if cache is not None:
            for i in build:
                cache[inputs[i]] = result[i].copy()
            _trim_cache(cache, min(2 * result.nbytes, _ROW_CACHE_BYTES))
    return result


def _trim_cache(cache, budget):
    """Drop the rows cached longest ago until the cache fits in `budget` bytes (dicts
    keep insertion order, so the first key is the oldest)."""
    total = sum(row.nbytes for row in cache.values())
    for key in list(cache):
        if total <= budget:
            break
        total -= cache.pop(key).nbytes


def _compute_wavelet_normalisation(ui):
    """Per-frequency log-power statistics of the wavelet channel's spectrogram on the wavelet grid."""
    limits = ui.config[0].get("Wavelet_frequency_limits_hz", [0.25, 45])
    srate = ui.config[0]["Sampling_rate_hz"]
    ui.tf_freqs = np.geomspace(max(float(limits[0]), 0.1), min(float(limits[1]), srate / 2 - 0.25), 120)
    channel_idx = ui.channel_name_to_idx.get(ui.config[0].get("Wavelet_channel", ""), 0)
    if channel_idx == ui.channel_name_to_idx.get(ui.config[0].get("Channel_for_spectogram", ""), 0):
        power, freqs = ui.power, ui.freqs
    else:
        power, freqs = compute_spectogram(
            get_active_analysis_data(ui), ui.times, srate, channel_idx, ui.config[0]["Epoch_length_s"])
    log_power = np.log10(np.maximum(power, 1e-30))
    iqr = np.percentile(log_power, 75, axis=0) - np.percentile(log_power, 25, axis=0)
    rms = np.sqrt(np.mean(log_power ** 2, axis=0))
    ui.tf_norm_median = np.interp(ui.tf_freqs, freqs, np.median(log_power, axis=0))
    ui.tf_norm_iqr = np.interp(ui.tf_freqs, freqs, np.maximum(iqr, 1e-6))
    ui.tf_norm_rms = np.interp(ui.tf_freqs, freqs, np.maximum(rms, 1e-6))
    ui.tf_norm_median_linear = np.interp(ui.tf_freqs, freqs, np.maximum(np.median(power, axis=0), 1e-30))


def _compute_spectrogram(ui):
    ui.power, ui.freqs, ui.freqsOI, ui.swa, ui.slope = spectogram_to_ui(ui)


def _reset_wavelet_cache(ui):
    ui.tf_cache = {}


_COMPUTE = {
    "spectrogram": _compute_spectrogram,
    "wavelet_normalisation": _compute_wavelet_normalisation,
    "epoch_periodograms": precompute_all_epoch_periodograms,
    "wavelet_cache": _reset_wavelet_cache,
}

# ui attributes holding the data of each part kept in the disk cache
_PART_DATA = {
    "spectrogram": ("power", "freqs", "swa", "slope"),
    "wavelet_normalisation": ("tf_freqs", "tf_norm_median", "tf_norm_iqr", "tf_norm_rms", "tf_norm_median_linear"),
    "epoch_periodograms": ("epoch_periodogram_freqs", "epoch_periodogram_power"),
}


def _compute_groups(ui, compute):
    """`compute` split into groups that must run one after the other; the parts inside
    a group run at the same time. They write different ui attributes and spend their
    time in FFTs, which release the GIL, so they really do overlap. The only order
    that matters is that the wavelet normalisation reuses ui.power when its channel is
    the spectrogram's."""
    if not compute:
        return ()
    index = getattr(ui, "channel_name_to_idx", {})
    shared = (index.get(ui.config[0].get("Wavelet_channel", ""), 0)
              == index.get(ui.config[0].get("Channel_for_spectogram", ""), 0))
    if shared and "spectrogram" in compute and "wavelet_normalisation" in compute:
        return (("spectrogram",), tuple(part for part in compute if part != "spectrogram"))
    return (tuple(compute),)


class _Store:
    """The module's state for one opened recording (one primary raw array). disk
    mirrors the disk cache: per part, (inputs, data). rows / overlay_row cache
    displayed rows by their inputs, parts caches analysis data by its inputs, so
    that undoing a settings change (or going back to a channel looked at before)
    costs nothing."""

    def __init__(self, raw, disk):
        self.raw = raw
        self.state = EMPTY
        self.disk = disk
        self.rows = {}
        self.overlay_rows = {}
        self.parts = {part: dict([entry]) for part, entry in disk.items()}

    def cached_keys(self):
        """Per analysis part, the inputs its cached results were computed from."""
        return {part: set(entries) for part, entries in self.parts.items()}

    def remember(self, part, inputs, data):
        entries = self.parts.setdefault(part, {})
        entries[inputs] = data
        for key in list(entries)[:-_PART_CACHE_ENTRIES]:
            del entries[key]


def _store(ui):
    """The current recording's store; a newly opened recording starts empty, with
    the entries of its disk cache file (an old-layout file has none)."""
    store = getattr(ui, "_displayed_signal", None)
    if store is None or store.raw is not ui.eeg_data:
        cache = read_cache(ui)
        disk = {part: cache[part] for part in _PART_DATA
                if isinstance(cache.get(part), tuple) and len(cache[part]) == 2}
        store = ui._displayed_signal = _Store(ui.eeg_data, disk)
    return store


def _execute(ui, store, p, report=None):
    """Carry out plan p (pure compute, no GUI objects: may run on a worker thread).
    report(text), if given, is called with the busy indicator text matching the
    step about to run."""
    report = report or (lambda text: None)
    channels, srate = ui.config[1], ui.config[0]["Sampling_rate_hz"]
    if None in p.rows or (p.overlay_rows is not None and None in p.overlay_rows):
        report("Filtering…")
    ui.eeg_data_display = _assembled(
        getattr(ui, "eeg_data_display", None), p.rows, ui.eeg_data, channels, srate,
        store.rows, [p.state.rows[name] for name in p.state.order])
    ui.eeg_data_display_ref = None if p.overlay_rows is None else _assembled(
        ui.eeg_data_display_ref, p.overlay_rows, ui.eeg_data_ref, channels, srate,
        store.overlay_rows, [p.state.overlay_rows[name] for name in p.state.order])
    store.state = store.state._replace(
        order=p.state.order, rows=p.state.rows,
        overlay_rows=p.state.overlay_rows, overlay_signal=p.state.overlay_signal)

    for part in PARTS:
        if part in p.restore:
            for name, value in store.parts[part][p.state.parts[part]].items():
                setattr(ui, name, value)
    for group in _compute_groups(ui, p.compute):
        for part in group:
            if part not in INSTANT_PARTS:
                report(_part_label(part))
                break
        if len(group) == 1:
            _COMPUTE[group[0]](ui)
        else:
            list(_POOL.map(lambda part: _COMPUTE[part](ui), group))
        for part in group:
            if part in _PART_DATA:
                store.remember(part, p.state.parts[part],
                               {name: getattr(ui, name) for name in _PART_DATA[part]})
    if "spectrogram" in p.restore:
        ui.freqsOI = freqs_of_interest(ui.freqs, ui.config)
        if getattr(ui, "slope", None) is None:  # cache file written before the slope existed
            ui.slope = compute_slope(ui.power, ui.freqs)

    for part in p.write:
        store.disk[part] = (p.state.parts[part], store.parts[part][p.state.parts[part]])
    if p.write:
        write_cache(ui, store.disk)
    store.state = p.state


def settings_changed(ui, callback=None):
    """Bring the displayed signal and the analysis data up to date with the current
    settings, doing only the work required; then redraw, save the configuration
    and call callback."""
    store = _store(ui)
    rebuild_channel_index(ui)  # the analysis parts look their channel up by name
    p = plan(
        store.state, ui.config[1], ui.config[0],
        getattr(ui, "eeg_data_ref", None),
        getattr(ui, "analysis_source", "original") == "overlay",
        store.cached_keys(),
    )

    def done(_=None):
        redraw_parts(ui, set(p.restore) | set(p.compute))
        save_configuration(ui)
        if callback is not None:
            callback()

    label = busy_label(p)
    if label is None:
        _execute(ui, store, p)
        done()
    else:
        run_busy(ui, label, lambda report: _execute(ui, store, p, report), done)


def channel_renamed(ui, old_name, new_name):
    """Rename channel old_name to new_name (see channel_settings.rename_channel) and
    refresh the names shown; nothing is rebuilt or recomputed."""
    rename_channel(ui.config[1], ui.config[0], old_name, new_name)
    store = getattr(ui, "_displayed_signal", None)
    if store is not None:
        store.state = renamed(store.state, old_name, new_name)
    rebuild_channel_index(ui)
    redraw_gui(ui)
    freqs, power, channel_name = compute_epoch_periodogram(ui, ui.this_epoch)
    ui.RectanglePower.update_powerline(freqs, power, channel_name)
    save_configuration(ui)
