from .epoch_navigator import navigate_to


def prev_epoch(ui):
    if ui.this_epoch > 0:
        navigate_to(ui, ui.this_epoch - 1)
