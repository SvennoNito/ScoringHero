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
from config.default_config import default_configuration
from config.write_configuration import save_configuration
from filter.apply_filter import apply_filter
from signal_processing.compute_epoch_periodogram import (
    all_epoch_periodograms,
    compute_epoch_periodogram,
)
from signal_processing.compute_slope import compute_slope_and_baseline
from signal_processing.compute_spectogram import compute_spectogram
from signal_processing.compute_swa import compute_swa
from signal_processing.freqs_of_interest import freqs_of_interest
from utilities.busy_indicator import run_busy
from utilities.channel_index import rebuild_channel_index
from utilities.overlay_state import get_active_analysis_data
from utilities.navigation import SETTINGS

# An analysis part is declared once, here:
# name: its name in plans, states and caches; label: the busy indicator text while it
# computes; channel: the general-settings key naming the channel it analyses; keys:
# the other general-settings keys its result depends on; compute: a pure function
# (rows, times, srate, settings) -> {ui attribute: value}, where rows is the analysed
# (channels x samples) array and settings holds exactly the declared keys, with the
# channel key resolved to a row index. A part therefore cannot read a setting it did
# not declare, which is what keeps its cache key and its computation from drifting
# apart.
Part = namedtuple("Part", "name label channel keys compute")

# What the epoch grid of every part depends on.
_EPOCHING = ("Sampling_rate_hz", "Epoch_length_s", "Extension_epoch_s")
# The defaults of every declared key: the configuration's own, never restated here.
_DEFAULTS = default_configuration(0, 0, [])[0]


def _spectrogram(rows, times, srate, settings):
    """Per-epoch Welch spectrogram of the spectrogram channel, with its slow-wave
    activity, aperiodic slope and aperiodic baseline."""
    power, freqs = compute_spectogram(
        rows, times, srate, settings["Channel_for_spectogram"], settings["Epoch_length_s"])
    slope, baseline = compute_slope_and_baseline(power, freqs)
    return {"power": power, "freqs": freqs, "swa": compute_swa(power, freqs),
            "slope": slope, "slope_baseline": baseline}


def _wavelet_normalisation(rows, times, srate, settings):
    """Per-frequency log-power statistics of the wavelet channel's spectrogram on the
    wavelet frequency grid."""
    limits = settings["Wavelet_frequency_limits_hz"]
    tf_freqs = np.geomspace(max(float(limits[0]), 0.1), min(float(limits[1]), srate / 2 - 0.25), 120)
    power, freqs = compute_spectogram(
        rows, times, srate, settings["Wavelet_channel"], settings["Epoch_length_s"])
    log_power = np.log10(np.maximum(power, 1e-30))
    iqr = np.percentile(log_power, 75, axis=0) - np.percentile(log_power, 25, axis=0)
    rms = np.sqrt(np.mean(log_power ** 2, axis=0))
    return {
        "tf_freqs": tf_freqs,
        "tf_norm_median": np.interp(tf_freqs, freqs, np.median(log_power, axis=0)),
        "tf_norm_iqr": np.interp(tf_freqs, freqs, np.maximum(iqr, 1e-6)),
        "tf_norm_rms": np.interp(tf_freqs, freqs, np.maximum(rms, 1e-6)),
        "tf_norm_median_linear": np.interp(tf_freqs, freqs, np.maximum(np.median(power, axis=0), 1e-30)),
    }


def _epoch_periodograms(rows, times, srate, settings):
    """Welch periodogram of every epoch of the periodogram channel, raw and untrimmed."""
    freqs, power = all_epoch_periodograms(
        rows[settings["Periodogram_channel"]], times.starts, times.ends, srate)
    return {"epoch_periodogram_freqs": freqs, "epoch_periodogram_power": power}


def _wavelet_cache(rows, times, srate, settings):
    """The wavelet panel's per-epoch log-power cache; emptying it is the whole
    recompute."""
    return {"tf_cache": {}}


_PARTS = {part.name: part for part in (
    Part("spectrogram", "Computing spectrogram…", "Channel_for_spectogram",
         _EPOCHING, _spectrogram),
    Part("wavelet_normalisation", "Computing…", "Wavelet_channel",
         _EPOCHING + ("Wavelet_frequency_limits_hz",), _wavelet_normalisation),
    Part("epoch_periodograms", "Computing…", "Periodogram_channel",
         _EPOCHING, _epoch_periodograms),
    Part("wavelet_cache", "Computing…", "Wavelet_channel",
         _EPOCHING + ("Wavelet_frequency_limits_hz", "Wavelet_frequency_scale",
                      "Wavelet_display_mode"), _wavelet_cache),
)}

# Analysis part names, in declaration order.
PARTS = tuple(_PARTS)
# Parts whose recompute is instant (clearing a cache): no busy indicator, no full
# redraw, and nothing worth keeping in a cache.
INSTANT_PARTS = ("wavelet_cache",)
# Parts whose results are kept in the RAM and disk caches.
CACHED_PARTS = tuple(name for name in PARTS if name not in INSTANT_PARTS)
# How many results per analysis part stay in RAM: enough to flip between a couple of
# channels or settings and get every earlier one back for free.
_PART_CACHE_ENTRIES = 6
# Upper bound on the cached displayed rows: two displayed signals' worth, so that
# switching every channel's filter and switching it back is still free, but never
# more than this on a long high-density recording.
_ROW_CACHE_BYTES = 1 << 30
# The analysis parts are computed at the same time: they are pure, and spend their
# time in FFTs, which release the GIL, so they really do overlap.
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
# or disk) / to recompute; write: parts to write to the disk cache. settings: per
# part, the settings to compute it from. state: the stored state once the plan is
# carried out.
Plan = namedtuple("Plan", "rows overlay_rows restore compute write settings state")


def _hashable(value):
    """value as something a cache key can hold: settings are plain JSON."""
    return tuple(value) if isinstance(value, list) else value


def part_settings(part, general, order):
    """The settings of `part`: the value of every key it declares (the configuration's
    default where the recording has none), its channel key resolved to the row index
    of that channel in `order`. An unknown analysis channel means the first."""
    settings = {key: general.get(key, _DEFAULTS[key]) for key in part.keys}
    settings[part.channel] = order.index(general[part.channel]) if general.get(part.channel) in order else 0
    return settings


def _part_inputs(part, settings, rows, order, source):
    """What the part's result depends on: the inputs of the row it analyses (so the
    cache survives renaming and reordering channels), the analysed signal, and the
    value of every key the part declares."""
    analysed = rows[order[settings[part.channel]]] if order else None
    return (analysed, source) + tuple(_hashable(settings[key]) for key in part.keys)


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
    settings = {name: part_settings(part, general, order) for name, part in _PARTS.items()}
    parts = {name: _part_inputs(_PARTS[name], settings[name], rows, order, source)
             for name in PARTS}
    stale = [part for part in PARTS
             if state.parts.get(part) != parts[part] or (source == "overlay" and not same_overlay)]
    restore = tuple(part for part in stale if part in CACHED_PARTS and parts[part] in cached.get(part, ()))
    compute = tuple(part for part in stale if part not in restore)
    write = tuple(part for part in compute if part in CACHED_PARTS) if source == "original" else ()
    return Plan(
        kept(state.rows, rows),
        None if overlay_signal is None else kept(state.overlay_rows if same_overlay else {}, rows),
        restore, compute, write, settings,
        State(order, rows, {} if overlay_signal is None else rows, overlay_signal, parts),
    )


def busy_label(p):
    """Busy indicator text for the first real step plan p runs; None when it holds
    no real work (no row to build, only instant parts to recompute). _execute
    reports the text again, correctly, as each later step starts."""
    if None in p.rows or (p.overlay_rows is not None and None in p.overlay_rows):
        return "Filtering…"
    real = [part for part in p.compute if part not in INSTANT_PARTS]
    return _PARTS[real[0]].label if real else None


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


class _Store:
    """The module's state for one opened recording (one primary raw array). disk
    mirrors the disk cache: per part, (inputs, data). rows / overlay_row cache
    displayed rows by their inputs, parts caches analysis data by its inputs, so
    that undoing a settings change (or going back to a channel looked at before)
    costs nothing. results holds the data of the parts the last plan restored or
    recomputed, waiting to be applied to the window."""

    def __init__(self, raw, disk):
        self.raw = raw
        self.state = EMPTY
        self.disk = disk
        self.rows = {}
        self.overlay_rows = {}
        self.parts = {part: dict([entry]) for part, entry in disk.items()}
        self.results = {}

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
        disk = {part: cache[part] for part in CACHED_PARTS
                if isinstance(cache.get(part), tuple) and len(cache[part]) == 2}
        store = ui._displayed_signal = _Store(ui.eeg_data, disk)
    return store


def _execute(ui, store, p, report=None):
    """Carry out plan p (pure compute, no GUI objects: may run on a worker thread).
    The analysis results land in store.results, for _apply to write to the window.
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

    results = {part: store.parts[part][p.state.parts[part]] for part in p.restore}
    if p.compute:
        real = [part for part in p.compute if part not in INSTANT_PARTS]
        if real:
            report(_PARTS[real[0]].label)
        rows = get_active_analysis_data(ui)

        def run(part):
            return _PARTS[part].compute(rows, ui.times, srate, p.settings[part])

        for part, data in zip(p.compute, _POOL.map(run, p.compute)):
            results[part] = data
            if part in CACHED_PARTS:
                store.remember(part, p.state.parts[part], data)
    store.results = results

    for part in p.write:
        store.disk[part] = (p.state.parts[part], results[part])
    if p.write:
        write_cache(ui, store.disk)
    store.state = p.state


def _apply(ui, results):
    """Write the analysis results of the parts the plan restored or recomputed to the
    window. The frequencies of interest are not part of any result: they follow the
    display limits, which no part depends on, so they are derived here every time."""
    for data in results.values():
        for name, value in data.items():
            setattr(ui, name, value)
    if "spectrogram" in results:
        if results["spectrogram"].get("slope_baseline") is None:
            # cache file written before the slope and its baseline existed
            ui.slope, ui.slope_baseline = compute_slope_and_baseline(ui.power, ui.freqs)
        ui.freqsOI = freqs_of_interest(ui.freqs, ui.config)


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
        _apply(ui, store.results)
        ui.navigation.paint(SETTINGS, set(p.restore) | set(p.compute))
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
    ui.navigation.paint(SETTINGS)
    freqs, power, channel_name = compute_epoch_periodogram(ui, ui.this_epoch)
    ui.RectanglePower.update_powerline(freqs, power, channel_name)
    save_configuration(ui)
