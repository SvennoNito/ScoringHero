import os

from scoring_model.event_records import events_to_records
from scoring_model.formats import write_scoringhero
from scoring_model.provenance import next_meta, read_meta

# path -> (stat signature of the file we wrote, the meta we wrote). Re-reading the file
# we just wrote only to grow its history costs more than the save itself; the signature
# makes the shortcut give way as soon as anything else touched the file.
_written = {}


def _signature(path):
    try:
        info = os.stat(path)
    except OSError:
        return None
    return info.st_mtime_ns, info.st_size


def write_scoring(scoring, events, path):
    """Write the shared stage-and-event file, stamped with the running ScoringHero
    version; the save history of the file being overwritten is carried over. Raises on
    failure; the GUI reports it."""
    signature, (known_signature, known_meta) = _signature(path), _written.get(path, (None, None))
    previous = known_meta if signature is not None and signature == known_signature else read_meta(path)
    meta = next_meta(previous)
    write_scoringhero(scoring, path, events_to_records(events), meta=meta)
    _written[path] = (_signature(path), meta)
