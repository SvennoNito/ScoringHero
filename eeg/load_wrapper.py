from collections import namedtuple
from config.channel_settings import append_channels
from config.write_configuration import write_configuration
from config.load_configuration import load_configuration
from scoring.scoring_import_comparison import clear_comparison
from scoring_model.clean_sync import sync_clean
from scoring_model.formats import load_scoringhero
from scoring_model.scoring import Scoring
from widgets.resolveDialog import resolve_loaded
from scoring_model.event_records import add_records, events_from_records
from .datatypes import resolve_scoring_path
from .load_physio import LengthMismatch, add_physio_batch_with_resolutions
from .recording_import import load_recording
from .physio_event_assignment_dialog import ask_physio_event_records
from .physio_length_mismatch_dialog import PhysioLengthMismatchDialog
from .physio_signal_or_event_dialog import PhysioSignalOrEventDialog
from .physio_signal_details_dialog import PhysioSignalDetailsDialog
from .number_of_epochs import number_of_epochs
from . import physio_intake
from signal_processing.times_vector import times_vector
from utilities.apply_tf_visibility import apply_tf_visibility
from utilities.channel_index import rebuild_channel_index
from utilities.enable_recording_ui import enable_recording_ui
from export.export_sleep_report import update_export_menu_state
from utilities.busy_indicator import run_busy
from utilities.hypnogram_data import hypnogram_data
from utilities.overlay_state import drop_overlay_signal
from .displayed_signal import settings_changed

# What loading a recording produced, off the GUI thread: the Recording itself and the
# ScoringHero scoring file found next to it (None if there is none).
LoadedRecording = namedtuple("LoadedRecording", "recording scoring")


def _repair_stored_sampling_rate(ui, srate):
    """A recording saved by an older loader may store a different sampling rate than
    the loader now reports. Refresh the stored rate (other settings are kept); the
    cached derived data no longer matches its inputs and is rebuilt."""
    if ui.config[0]["Sampling_rate_hz"] == srate:
        return
    ui.config[0]["Sampling_rate_hz"] = srate
    write_configuration(f"{ui.filename}.config.json", ui.config)


def _reset_for_new_recording(ui):
    ui.slope = ui.slope_baseline = None  # belong to the previous recording until the spectrogram is there
    ui.navigation.reset()  # first epoch, no scrolling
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
    for question in physio_intake.questions(filenames):
        choice_dialog = PhysioSignalOrEventDialog(question.name)
        if not choice_dialog.exec():
            return None

        if choice_dialog.get_choice() == "event":
            resolutions[question.path] = physio_intake.EVENT
            continue

        details_dialog = PhysioSignalDetailsDialog(question.name, question.default_names)
        if not details_dialog.exec():
            return None
        resolutions[question.path] = physio_intake.signal(
            question.name, details_dialog.get_sampling_rate(), details_dialog.get_channel_names()
        )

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
    _show_loaded(ui, _load_heavy(ui.filename, datatype, extra_files, resolutions))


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
    filename = ui.filename
    run_busy(ui, "Loading recording…",
             lambda report: _load_heavy(filename, datatype, extra_files, resolutions),
             lambda loaded: _show_loaded(ui, loaded), on_error)


def _load_heavy(filename, datatype, extra_files, resolutions):
    """Pure-compute half of loading, run on a worker thread: reads the recording's
    file(s) and the scoring file next to them into a LoadedRecording. It touches
    neither the main window nor the disk otherwise -- every write lives in
    _show_loaded."""
    recording = load_recording(filename, datatype, extra_files, resolutions)
    path = resolve_scoring_path(filename)
    return LoadedRecording(recording, load_scoringhero(path) if path else None)


def _show_loaded(ui, loaded):
    """GUI-thread half of loading: make the Recording the heavy step built the open
    recording (its channel configuration is read here, and a stored sampling rate the
    loader disagrees with is corrected and written back), build the primary scoring
    (resolving a mismatching file with the user; cancel or no file gives an empty
    scoring, and nothing is written until the first edit) and the annotation objects,
    then the displayed signal and analysis data (from the disk cache where still
    valid), drawing every panel."""
    recording = loaded.recording
    # Raw data stays in file order; each channel shows the file signal at its Signal_index
    ui.eeg_data = recording.data
    ui.signal_names = recording.channel_names
    ui.config = load_configuration(f"{ui.filename}.config.json", recording.n_channels,
                                   recording.srate, recording.channel_names,
                                   ui.app_path, units=recording.units)
    _repair_stored_sampling_rate(ui, recording.srate)

    epoch_length_s = ui.config[0]["Epoch_length_s"]
    ui.numepo = number_of_epochs(recording.n_samples, recording.srate, epoch_length_s)
    times_vector(ui)

    n_epochs = ui.numepo
    scoring_file = loaded.scoring
    scoring, events = None, []
    if scoring_file is not None:
        scoring = resolve_loaded(ui, scoring_file, n_epochs, epoch_length_s)
        events = scoring_file.events
    ui.scoring = scoring if scoring is not None else Scoring(n_epochs, epoch_length_s)
    ui.events = events_from_records(events, epoch_length_s, n_epochs)
    add_records(ui.events, ask_physio_event_records(recording.event_values, epoch_length_s))
    # Artefact-slot (slot 0) events mark their epochs unclean; the scoring just built
    # knows nothing about them yet.
    sync_clean(ui.scoring, set(), ui.events.artefact_epochs())
    ui.EpochCounter.set_total(ui.numepo)

    def shown():
        ui.navigation.reset()  # the slider scale follows the recording's epoch length
        apply_tf_visibility(ui)
        update_export_menu_state(ui)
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
    existing_data, existing_srate = ui.eeg_data, ui.config[0]["Sampling_rate_hz"]
    run_busy(ui, "Adding signal…",
             lambda report: _add_signal_heavy(filenames, resolutions, existing_data, existing_srate),
             lambda result: _show_added(ui, result), on_error)


def _add_signal_heavy(filenames, resolutions, existing_data, existing_srate):
    """Pure-compute half of adding (no GUI objects, runs on a worker thread). Returns
    (eeg_data, srate, new_channel_names, new_units, event_values), or a LengthMismatch
    if the incoming batch resolves to more samples than the open recording (resolved on
    the GUI thread afterwards, in _show_added: the actual resulting lengths are only
    known once this heavy step has parsed and resampled the batch)."""
    return add_physio_batch_with_resolutions(filenames, resolutions, existing_data, existing_srate)


def _resolve_length_mismatch(ui, mismatch):
    """Ask the user to truncate the incoming batch or extend the recording (ticket
    #114). Returns (result, extend_requested) in the shape _show_added expects from a
    resolved add_physio_batch_with_resolutions call, or None if the dialog was
    cancelled (the caller aborts the whole Add, nothing changes)."""
    existing_epochs, new_epochs = physio_intake.mismatch_epochs(
        mismatch, ui.config[0]["Epoch_length_s"]
    )
    dialog = PhysioLengthMismatchDialog(existing_epochs, new_epochs)
    if not dialog.exec():
        return None
    return physio_intake.resolve_mismatch(mismatch, dialog.get_choice())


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

    # Through edit_events: an Add is an edit, so the Scoring clean flags follow the
    # artefact slot and the scoring file is written.
    records = ask_physio_event_records(event_values, epoch_length_s)
    if records:
        ui.edit_events(lambda events: add_records(events, records))
    # settings_changed's repaint leaves the hypnogram alone when the batch touched no
    # channels (an Event-only Add): redraw the hypnogram's events unconditionally so
    # newly added events show up without a channel change forcing it.
    ui.HypnogramWidget.update_events(hypnogram_data(ui))
    settings_changed(ui, lambda: apply_tf_visibility(ui))
