from scoring_model.scoring import HUMAN
from .navigation import goto, paint, snap


def score_stage(value, ui):
    # A scrolled view snaps back onto the epoch grid first: the stage is written to the
    # epoch the panel shows, not to the one it was scrolled away from.
    snap(ui)
    if value is None:
        ui.scoring.set(ui.this_epoch, None)
    else:
        channels = [config["Channel_name"] for config in ui.config[1] if config["Display_on_screen"] == 1]
        ui.scoring.set(ui.this_epoch, value, HUMAN, None, channels)

    # Update hypnogram
    ui.HypnogramWidget.update_hypnogram(ui)

    ui.save_scoring()
    # Advance unless on the last epoch, but always repaint
    goto(ui, ui.this_epoch + 1)
    paint(ui)
