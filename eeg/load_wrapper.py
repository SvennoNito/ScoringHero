import os
import numpy as np
from config.channel_settings import append_channels
from config.write_configuration import write_configuration
from config.load_configuration import load_configuration
from scoring.scoring_import_comparison import clear_comparison
from scoring_model.clean_sync import sync_clean
from scoring_model.formats import load_scoringhero
from scoring_model.scoring import Scoring
from widgets.resolveDialog import resolve_loaded
from scoring_model.event_records import events_from_records
from .datatypes import DATATYPES, resolve_scoring_path
from .load_physio import (
    LengthMismatch,
    add_physio_batch_with_resolutions,
    classify_physio_file,
    default_signal_overrides,
    load_physio_batch_with_resolutions,
)
from .physio_event_assignment_dialog import assign_physio_events
from .physio_length_mismatch_dialog import PhysioLengthMismatchDialog
from .physio_signal_or_event_dialog import PhysioSignalOrEventDialog
from .physio_signal_details_dialog import PhysioSignalDetailsDialog
from .number_of_epochs import number_of_epochs
from signal_processing.times_vector import times_vector
from utilities.apply_tf_visibility import apply_tf_visibility
from utilities.channel_index import rebuild_channel_index
from utilities.enable_recording_ui import enable_recording_ui
from utilities.refresh_gui import _update_export_menu_state
from utilities.busy_indicator import run_busy
from utilities.overlay_state import drop_overlay_signal
from utilities.view_offset import reset as reset_view_offset
from .displayed_signal import settings_changed


def load_single(filename_prefix, datatype):
    """Load a single EEG file and return (eeg_data, srate, channel_names, units).

    All signals are at the common (highest native) sampling rate srate.
    """
    return DATATYPES[datatype].load(filename_prefix)


def _repair_stored_sampling_rate(ui, srate):
    """A recording saved by an older loader may store a different sampling rate than
    the loader now reports. Refresh the stored rate (other settings are kept); the
    cached derived data no longer matches its inputs and is rebuilt."""
    if ui.config[0]["Sampling_rate_hz"] == srate:
        return
    ui.config[0]["Sampling_rate_hz"] = srate
    write_configuration(f"{ui.filename}.config.json", ui.config)


def _reset_for_new_recording(ui):
    ui.this_epoch = 0
    ui.slope = None  # belongs to the previous recording until the spectrogram is there
    reset_view_offset(ui)
    ui.SessionClock.restart()  # the session clock counts the time spent on this recording
    clear_comparison(ui)  # a comparison scoring belongs to the previous recording

    # A newly loaded primary recording invalidates any loaded overlay signal
    # (different duration/channels), so drop it and reset the related menu state.
    drop_overlay_signal(ui)
    ui.eeg_data_display_ref = None

    # Reset filter window so it is recreated with the new channel configuration
    ui.FilterWindow = None


def _resolve_physio_ambiguities(ui, datatype, extra_files):
    """For a physio batch, classify every file and prompt once per file with no
    sidecar JSON at all: Signal-or-Event first, then (if Signal) sampling rate +
    channel name(s) in one dialog, defaults from the file itself. Returns the
    resolutions dict load_physio_batch_with_resolutions expects (empty if nothing is
    ambiguous), or None if the user cancelled a prompt (the caller should abort the
    load without raising).

    Runs synchronously on the GUI thread, before any busy-indicator worker thread is
    spawned: the dialogs it shows can't run anywhere else.
    """
    if datatype != "physio":
        return {}

    filenames = [f"{ui.filename}.tsv.gz", *(extra_files or [])]
    return _resolve_physio_filenames(filenames)


def _resolve_physio_filenames(filenames):
    """Shared per-file Signal-or-Event + rate/names prompt loop for a batch of physio
    filenames with no sidecar JSON at all (classify_physio_file returns "unknown" for
    these): used both by Load signal's physio path (_resolve_physio_ambiguities, above)
    and by Add signal (add_signal_wrapper_busy, below). Returns the resolutions dict
    load_physio_batch_with_resolutions/add_physio_batch_with_resolutions expect (empty
    if nothing is ambiguous), or None if the user cancelled a prompt.

    Runs synchronously on the GUI thread, before any busy-indicator worker thread is
    spawned: the dialogs it shows can't run anywhere else.
    """
    resolutions = {}
    for f in filenames:
        if classify_physio_file(f) != "unknown":
            continue

        choice_dialog = PhysioSignalOrEventDialog(os.path.basename(f))
        if not choice_dialog.exec():
            return None

        if choice_dialog.get_choice() == "event":
            resolutions[f] = ("event",)
            continue

        _, default_names = default_signal_overrides(f)
        details_dialog = PhysioSignalDetailsDialog(os.path.basename(f), default_names)
        if not details_dialog.exec():
            return None
        srate = details_dialog.get_sampling_rate()
        if srate is None or srate <= 0:
            raise ValueError(
                f"'{os.path.basename(f)}': enter a valid positive sampling rate."
            )
        resolutions[f] = ("signal", srate, details_dialog.get_channel_names())

    return resolutions


def load_wrapper(ui, datatype, extra_files=None):
    """Load at startup: reading the files blocks, building the displayed signal and
    the analysis data runs under the busy indicator. No `on_error` here (startup-only,
    for the example recording, never a user file pick): a resolution ValueError is
    allowed to propagate, as callers/tests of this entry point already expect."""
    _reset_for_new_recording(ui)
    ui.datatype = datatype
    resolutions = _resolve_physio_ambiguities(ui, datatype, extra_files)
    if resolutions is None:
        return
    loaded = _load_heavy(ui, datatype, extra_files, resolutions)
    _show_loaded(ui, loaded)


def load_wrapper_busy(ui, datatype, extra_files, on_error):
    """Load with the heavy step off the GUI thread and a busy indicator on top."""
    _reset_for_new_recording(ui)
    ui.datatype = datatype
    try:
        resolutions = _resolve_physio_ambiguities(ui, datatype, extra_files)
    except ValueError as e:
        on_error(e)
        return
    if resolutions is None:
        return
    run_busy(ui, "Loading recording…",
             lambda report: _load_heavy(ui, datatype, extra_files, resolutions),
             lambda loaded: _show_loaded(ui, loaded), on_error)


def _load_heavy(ui, datatype, extra_files, resolutions):
    """Pure-compute half of loading (no GUI objects). Returns the loaded ScoringHero file (None if there is none)."""
    if datatype == "physio":
        primary_path = f"{ui.filename}.tsv.gz"
        ui.eeg_data, srate, channel_names, units, event_values = load_physio_batch_with_resolutions(
            [primary_path, *(extra_files or [])], resolutions
        )
        if srate is None:
            raise ValueError(
                "The selected file(s) contain only event markers, with no signal file. "
                "A new recording needs at least one signal file to define its channels "
                "and length."
            )
    else:
        ui.eeg_data, srate, channel_names, units = load_single(ui.filename, datatype)

        if extra_files:
            for filepath in extra_files:
                prefix, _ = os.path.splitext(filepath)
                extra_data, extra_srate, extra_channel_names, extra_units = load_single(prefix, datatype)
                if extra_srate != srate:
                    raise ValueError(
                        f"Sampling rate mismatch: primary file has {srate} Hz, "
                        f"but '{os.path.basename(filepath)}' has {extra_srate} Hz."
                    )
                if extra_data.shape[1] != ui.eeg_data.shape[1]:
                    raise ValueError(
                        f"Sample count mismatch: primary file has {ui.eeg_data.shape[1]} samples, "
                        f"but '{os.path.basename(filepath)}' has {extra_data.shape[1]} samples. "
                        f"All files must have the same number of samples."
                    )
                ui.eeg_data = np.vstack([ui.eeg_data, extra_data])
                channel_names = channel_names + extra_channel_names
                units = units + extra_units

    ui._physio_event_values = event_values if datatype == "physio" else []

    try:
        numchans = ui.eeg_data.shape[0]
    except:
        numchans = 6

    # Raw data stays in file order; each channel shows the file signal at its Signal_index
    ui.signal_names = channel_names
    ui.config = load_configuration(f"{ui.filename}.config.json", numchans, srate, channel_names, ui.app_path, units=units)
    _repair_stored_sampling_rate(ui, srate)

    ui.numepo = number_of_epochs(
        ui.eeg_data.shape[1],
        ui.config[0]["Sampling_rate_hz"],
        ui.config[0]["Epoch_length_s"],
    )
    path = resolve_scoring_path(ui.filename)
    loaded = load_scoringhero(path) if path else None

    times_vector(ui)
    return loaded


def _show_loaded(ui, loaded):
    """GUI-thread half of loading: build the primary scoring (resolving a mismatching
    file with the user; cancel or no file gives an empty scoring, and nothing is
    written until the first edit) and the annotation objects, then the displayed
    signal and analysis data (from the disk cache where still valid), drawing every
    panel."""
    n_epochs, epoch_length_s = ui.numepo, ui.config[0]["Epoch_length_s"]
    scoring, events = None, []
    if loaded is not None:
        scoring = resolve_loaded(ui, loaded, n_epochs, epoch_length_s)
        events = loaded.events
    ui.scoring = scoring if scoring is not None else Scoring(n_epochs, epoch_length_s)
    ui.events = events_from_records(events, epoch_length_s, n_epochs)
    assign_physio_events(ui, ui._physio_event_values, epoch_length_s)
    ui.EpochCounter.set_total(ui.numepo)

    def shown():
        reset_view_offset(ui)  # the slider scale follows the recording's epoch length
        apply_tf_visibility(ui)
        _update_export_menu_state(ui)
        enable_recording_ui(ui)

    settings_changed(ui, shown)


def add_signal_wrapper_busy(ui, filenames, on_error):
    """Add a physio Signal/Event batch onto the already-open recording ("Add
    signal..."): classify and resolve ambiguity on the GUI thread (same per-file
    prompts as Load signal's physio path), then append under the busy indicator. The
    open recording's own file identity (ui.filename) is untouched; unlike Load signal,
    an Event-only batch is accepted."""
    try:
        resolutions = _resolve_physio_filenames(filenames)
    except ValueError as e:
        on_error(e)
        return
    if resolutions is None:
        return
    run_busy(ui, "Adding signal…",
             lambda report: _add_signal_heavy(ui, filenames, resolutions),
             lambda result: _show_added(ui, result), on_error)


def _add_signal_heavy(ui, filenames, resolutions):
    """Pure-compute half of adding (no GUI objects, runs on a worker thread). Returns
    (eeg_data, srate, new_channel_names, new_units, event_values), or a LengthMismatch
    if the incoming batch resolves to more samples than the open recording (resolved on
    the GUI thread afterwards, in _show_added: the actual resulting lengths are only
    known once this heavy step has parsed and resampled the batch)."""
    return add_physio_batch_with_resolutions(
        filenames, resolutions, ui.eeg_data, ui.config[0]["Sampling_rate_hz"]
    )


def _resolve_length_mismatch(ui, mismatch):
    """Ask the user to truncate the incoming batch or extend the recording (ticket
    #114). Returns (result, extend_requested) in the shape _show_added expects from a
    resolved add_physio_batch_with_resolutions call, or None if the dialog was
    cancelled (the caller aborts the whole Add, nothing changes)."""
    epoch_length_s = ui.config[0]["Epoch_length_s"]
    existing_epochs = number_of_epochs(mismatch.existing_length, mismatch.target_srate, epoch_length_s)
    new_epochs = number_of_epochs(mismatch.new_length, mismatch.target_srate, epoch_length_s)

    dialog = PhysioLengthMismatchDialog(existing_epochs, new_epochs)
    if not dialog.exec():
        return None

    if dialog.get_choice() == "truncate":
        new_data = mismatch.new_data[:, : mismatch.existing_length]
        combined = np.vstack([mismatch.resampled_existing, new_data])
        extend_requested = False
    else:
        pad = mismatch.new_length - mismatch.existing_length
        padded_existing = np.pad(mismatch.resampled_existing, ((0, 0), (0, pad)), mode="constant")
        combined = np.vstack([padded_existing, mismatch.new_data])
        extend_requested = True

    result = (combined, mismatch.target_srate, mismatch.new_channel_names, mismatch.new_units,
              mismatch.event_values)
    return result, extend_requested


def _show_added(ui, result):
    """GUI-thread half of adding: resolve a LengthMismatch (truncate or extend; cancel
    aborts the whole Add untouched) if the heavy step found one, then apply the
    appended eeg_data/channels/rate (if the batch had a Signal file; a resampled-up
    existing recording invalidates any loaded overlay signal and the cached filter
    window, same reasoning as a fresh load), assign the batch's Event values into the
    already-open recording's ui.events, redraw the hypnogram's events explicitly (an
    Event-only batch touches no channels, so settings_changed alone would otherwise
    skip the hypnogram), and rebuild the displayed signal and analysis data."""
    extend_requested = False
    if isinstance(result, LengthMismatch):
        resolved = _resolve_length_mismatch(ui, result)
        if resolved is None:
            return
        result, extend_requested = resolved

    eeg_data, srate, new_channel_names, new_units, event_values = result
    epoch_length_s = ui.config[0]["Epoch_length_s"]

    if new_channel_names:
        ui.eeg_data = eeg_data
        ui.config[0]["Sampling_rate_hz"] = srate
        ui.config[1] = append_channels(ui.config[1], new_channel_names, new_units)
        rebuild_channel_index(ui)
        ui.signal_names = ui.signal_names + new_channel_names
        ui.numepo = number_of_epochs(ui.eeg_data.shape[1], srate, epoch_length_s)
        ui.EpochCounter.set_total(ui.numepo)
        times_vector(ui)
        drop_overlay_signal(ui)
        ui.FilterWindow = None

        if extend_requested:
            # The recording grew: Scoring and Events must grow to match (the new
            # epochs start out unscored). A loaded comparison scoring belongs to the
            # old, shorter length and would no longer line up epoch-for-epoch with the
            # extended recording (disagreements()/next_disagreement() require equal
            # length), so it is dropped rather than left silently misaligned.
            ui.scoring = ui.scoring.extended(ui.numepo)
            ui.events.set_grid(epoch_length_s, ui.numepo)
            sync_clean(ui.scoring, set(), ui.events.artefact_epochs())
            clear_comparison(ui)

    assign_physio_events(ui, event_values, epoch_length_s)
    # settings_changed's redraw is lean (redraw_gui, no hypnogram) when the batch
    # touched no channels (an Event-only Add): redraw the hypnogram's events
    # unconditionally so newly added events show up without requiring a channel
    # change to force the spectrogram/hypnogram redraw.
    ui.HypnogramWidget.update_events(ui)
    settings_changed(ui, lambda: apply_tf_visibility(ui))
