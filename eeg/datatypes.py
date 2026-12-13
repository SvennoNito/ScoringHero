import os

from collections import namedtuple

from .load_bdf import load_bdf
from .load_edf import load_edf
from .load_eeglab import load_eeglab
from .load_physio import load_physio
from .load_r09 import load_r09
from scoring_model.formats import load_scoringhero

# One entry per supported EEG file type: the file dialog filter and a loader
# (filename_prefix -> (eeg_data, srate, channel_names, units)). Add a new type here.
# Loaders are dumb per-file adapters; merging a multi-file pick into one Recording is
# eeg.recording_import's job.
Datatype = namedtuple("Datatype", "file_filter load")

DATATYPES = {
    "eeglab": Datatype("*.mat", load_eeglab),
    "r09": Datatype("*.r09", load_r09),
    "edf": Datatype("*.edf", load_edf),
    "edfvolt": Datatype("*.edf", lambda prefix: load_edf(prefix, scale_to_uv=True)),
    "bdf": Datatype("*.bdf", load_bdf),
    "physio": Datatype("*.tsv.gz", load_physio),
}

SCORING_SUFFIX = ".scoring.json"
LEGACY_SCORING_SUFFIX = ".json"


def scoring_path(ui):
    """Where the shared stage-and-event file for the current recording is saved:
    always "<recording>.scoring.json", for every datatype."""
    return f"{ui.filename}{SCORING_SUFFIX}"


def strip_scoring_suffix(ui, path):
    """Inverse of scoring_path: the recording prefix a chosen "Write scoring file"
    path implies. Strips the full ".scoring.json" suffix (not just the last
    extension), so a chosen "X.scoring.json" round-trips to prefix "X"."""
    if path.endswith(SCORING_SUFFIX):
        return path[: -len(SCORING_SUFFIX)]
    return os.path.splitext(path)[0]


def resolve_scoring_path(prefix):
    """Which scoring file to load for the recording at `prefix`, or None.
    "<prefix>.scoring.json" wins if it exists; otherwise a legacy "<prefix>.json"
    is used, but only if it is a ScoringHero scoring (the same [records, events(, meta)]
    shape check the loader uses) -- a BIDS sidecar or any other JSON of that name
    is skipped silently. If both exist and the legacy file is also valid, a
    console note names both. Shared by "Open" and the sleep report script, so old
    scorings keep loading without duplicating this check."""
    scoring_file = f"{prefix}{SCORING_SUFFIX}"
    legacy_file = f"{prefix}{LEGACY_SCORING_SUFFIX}"

    def legacy_is_scoring():
        if not os.path.exists(legacy_file):
            return False
        try:
            load_scoringhero(legacy_file)
        except Exception:
            return False
        return True

    if os.path.exists(scoring_file):
        if legacy_is_scoring():
            print(f"Note: using '{scoring_file}'; legacy scoring '{legacy_file}' is also present and is ignored.")
        return scoring_file
    if legacy_is_scoring():
        return legacy_file
    return None
