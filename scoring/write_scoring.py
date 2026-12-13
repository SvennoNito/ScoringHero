from scoring_model.event_records import events_to_records
from scoring_model.formats import write_scoringhero
from scoring_model.provenance import next_meta, read_meta


def write_scoring(scoring, events, path):
    """Write the shared stage-and-event file, stamped with the running ScoringHero
    version; the save history of the file being overwritten is carried over. Raises on
    failure; the GUI reports it."""
    write_scoringhero(scoring, path, events_to_records(events), meta=next_meta(read_meta(path)))
