import os

from collections import namedtuple

from .load_bdf import load_bdf
from .load_edf import load_edf
from .load_eeglab import load_eeglab
from .load_physio import load_physio
from .load_r09 import load_r09

# One entry per supported EEG file type: the file dialog filter, a loader
# (filename_prefix -> (eeg_data, srate, channel_names, units)), and the suffix for the
# shared stage-and-event file. physio recordings are BIDS: "<prefix>.json" is already
# the mandatory metadata sidecar, so physio scoring uses a non-colliding suffix instead.
# Add a new type here.
Datatype = namedtuple("Datatype", "file_filter load scoring_suffix", defaults=(".json",))

DATATYPES = {
    "eeglab": Datatype("*.mat", load_eeglab),
    "r09": Datatype("*.r09", load_r09),
    "edf": Datatype("*.edf", load_edf),
    "edfvolt": Datatype("*.edf", lambda prefix: load_edf(prefix, scale_to_uv=True)),
    "bdf": Datatype("*.bdf", load_bdf),
    "physio": Datatype("*.tsv.gz", load_physio, ".scoring.json"),
}


def scoring_path(ui):
    """Where the shared stage-and-event file for the current recording lives. The
    suffix depends on the datatype: physio recordings are BIDS, so "<prefix>.json" is
    already the mandatory metadata sidecar and scoring must use a different suffix."""
    return f"{ui.filename}{DATATYPES[ui.datatype].scoring_suffix}"


def strip_scoring_suffix(ui, path):
    """Inverse of scoring_path: the recording prefix a chosen "Write scoring file"
    path implies. Strips the full datatype-specific suffix (not just the last
    extension, since physio's suffix is "*.scoring.json")."""
    suffix = DATATYPES[ui.datatype].scoring_suffix
    if path.endswith(suffix):
        return path[: -len(suffix)]
    return os.path.splitext(path)[0]
