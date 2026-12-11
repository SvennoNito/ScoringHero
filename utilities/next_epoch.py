from .epoch_navigator import navigate_to


def next_epoch(ui):
    if ui.this_epoch + 1 < ui.numepo:
        navigate_to(ui, ui.this_epoch + 1)
