"""The jump buttons: go to the next epoch of a given kind (see GLOSSARY: Jump button).

The queries themselves live in Scoring and Events; this module only names them and
hands the answer to navigation. A query that finds nothing returns None: the view stays
where it is.
"""

from utilities.navigation import goto

JUMP_QUERIES = {
    "unscored": lambda ui: ui.scoring.next_unscored(ui.this_epoch),
    "uncertain": lambda ui: ui.scoring.next_uncertain(ui.this_epoch),
    "transition": lambda ui: ui.scoring.next_transition(ui.this_epoch),
    "event": lambda ui: ui.events.next_event_epoch(ui.this_epoch),
    "human": lambda ui: ui.scoring.next_human(ui.this_epoch),
    "disagreement": lambda ui: ui.scoring.next_disagreement(ui.this_epoch,
                                                            ui.scoring_comparison),
}


def jump(ui, kind):
    """Show the next epoch of `kind`; None (no match) leaves the view alone."""
    target = JUMP_QUERIES[kind](ui)
    if target is not None:
        goto(ui, target)
