"""What the hypnogram panel draws, read off the main window once per redraw.

The panel itself takes this value: it knows nothing about the window.
"""

from typing import NamedTuple, Optional


class HypnogramData(NamedTuple):
    scoring: object  # the primary Scoring
    comparison: Optional[object]  # imported comparison Scoring, None without one
    events: object  # the Events whose markers sit above the stages
    numepo: int
    config: dict  # the recording's configuration (ui.config[0])
    swa: object  # slow-wave activity per epoch (grey curve)


def hypnogram_data(ui):
    return HypnogramData(
        scoring=ui.scoring,
        comparison=ui.scoring_comparison,
        events=ui.events,
        numepo=ui.numepo,
        config=ui.config[0],
        swa=getattr(ui, "swa", None),
    )
