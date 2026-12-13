from scoring_model.scoring import HUMAN




def score_stage(value, ui):
    channels = [config["Channel_name"] for config in ui.config[1] if config["Display_on_screen"] == 1]

    def edit(scoring):
        # The view has snapped back onto the epoch grid: the stage is written to the
        # epoch the panel shows, not to the one it was scrolled away from.
        if value is None:
            scoring.set(ui.this_epoch, None)
        else:
            scoring.set(ui.this_epoch, value, HUMAN, None, channels)

    ui.edit_scoring(edit)
    ui.navigation.goto(ui.this_epoch + 1)  # advance unless on the last epoch
