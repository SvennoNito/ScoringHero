from scoring_model.scoring import HUMAN


def score_not_sure(ui):
    # Toggle uncertainty: confidence 0 <-> none. Keeps the epoch's stage and channels.
    ui.navigation.snap()  # the key applies to the epoch the panel shows
    epoch = ui.this_epoch
    if ui.scoring.stage(epoch) is None:
        return  # an unscored epoch carries no confidence or source: nothing to write

    def edit(scoring):
        scoring.set(epoch, scoring.stage(epoch), HUMAN, change_value(scoring.confidence(epoch)),
                    scoring.channels(epoch), scoring.probabilities(epoch))

    ui.edit_scoring(edit)


def change_value(value):
    if value != 0:
        return 0
    else:
        return None
