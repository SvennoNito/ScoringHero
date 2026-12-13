from scoring_model.scoring import HUMAN


def score_not_sure(ui):
    # Toggle uncertainty: confidence 0 <-> none. Keeps the epoch's stage and channels.
    def edit(scoring):
        epoch = ui.this_epoch
        stage = scoring.stage(epoch)
        if stage is None:
            return  # an unscored epoch carries no confidence or source
        scoring.set(epoch, stage, HUMAN, change_value(scoring.confidence(epoch)),
                    scoring.channels(epoch), scoring.probabilities(epoch))

    ui.edit_scoring(edit)


def change_value(value):
    if value != 0:
        return 0
    else:
        return None
