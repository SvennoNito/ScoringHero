"""Import events from a BrainVision marker file (.vmrk).

Each `Mk<n>=<type>,<description>,<position>,<size>,<channel>` line becomes an event of
the marker's kind (its description, or its type when the description is empty). The
marker positions are sample numbers of the exported data, read at the open recording's
sampling rate. The user assigns every kind found in the file to an event slot (a
function key) and names it, in the same dialog the physio import uses.
"""

import os
from collections import namedtuple

from PySide6.QtWidgets import QFileDialog, QMessageBox

from scoring_model.event_records import POINT_EVENT_DURATION_S, sleeptrip_event_records, add_records
from .physio_event_assignment_dialog import PhysioEventAssignmentDialog

# One kind of marker found in the file: `value` is what the file calls it, `spans` its
# (start, end) times in seconds. `default_label` is what the dialog offers as its name.
MarkerKind = namedtuple("MarkerKind", "value default_label spans")


def parse_vmrk(path, srate):
    """The marker kinds of a .vmrk file, in order of first appearance. A marker with no
    size (or a size of one sample) becomes a short point event."""
    kinds = {}
    with open(path, "r", encoding="utf-8", errors="replace") as file:
        for line in file:
            line = line.strip()
            if not line.startswith("Mk") or "=" not in line:
                continue
            fields = line.split("=", 1)[1].split(",")
            if len(fields) < 3:
                continue
            marker_type, description = fields[0].strip(), fields[1].strip()
            try:
                position = int(fields[2])
                size = int(fields[3]) if len(fields) > 3 and fields[3].strip() else 0
            except ValueError:
                continue
            value = description or marker_type
            if not value:
                continue
            start = max(position - 1, 0) / srate  # .vmrk positions are 1-based
            end = start + (size / srate if size > 1 else POINT_EVENT_DURATION_S)
            kind = kinds.get(value)
            if kind is None:
                kind = kinds[value] = MarkerKind(value, value, [])
            kind.spans.append((start, end))
    return list(kinds.values())


def import_brainvision_markers(ui):
    """File → Import events → BrainVision markers: pick a .vmrk file, assign its marker
    kinds to event slots, and add them to the recording's events."""
    path, _ = QFileDialog.getOpenFileName(
        None, "Open BrainVision marker file", ui.default_data_path, "*.vmrk"
    )
    if not path:
        return
    ui.default_data_path = os.path.dirname(path)

    srate = ui.config[0]["Sampling_rate_hz"]
    try:
        kinds = parse_vmrk(path, srate)
    except OSError as error:
        QMessageBox.critical(ui, "Error", f"The marker file\n{path}\ncould not be read:\n\n{error}")
        return
    if not kinds:
        QMessageBox.information(ui, "No markers", f"No markers were found in\n{path}.")
        return

    dialog = PhysioEventAssignmentDialog(
        kinds,
        title="Assign BrainVision Markers to Slots",
        intro=(
            f"{os.path.basename(path)} contains {len(kinds)} kinds of marker, read at "
            f"{srate} Hz.\nTick the kinds you want to import and assign each one to an "
            "event slot (or 'Skip' to ignore it):\n"
            "Only slot A makes ScoringHero treat the covered epochs as artefacts."
        ),
    )
    if not dialog.exec():
        return
    mapping = dialog.get_mapping()

    epoch_length_s = ui.config[0]["Epoch_length_s"]
    records = []
    for kind in kinds:
        target = mapping.get(kind.value)
        if target is None:
            continue
        slot, label = target
        raw = [{"start": start, "stop": end} for start, end in kind.spans]
        records += sleeptrip_event_records(raw, slot, label, epoch_length_s)
    if records:
        ui.edit_events(lambda events: add_records(events, records))
