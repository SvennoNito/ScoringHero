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

    # advance=True: the next epoch is shown before the labels refresh, so the stage just
    # written is never flashed (except on the last epoch, where the view stays).
    ui.edit_scoring(edit, advance=True)
