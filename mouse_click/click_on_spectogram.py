


def click_on_spectogram(event, ui):
    epoch = ui.SpectogramWidget.coordinates_upon_mousclick(event)
    if epoch is not None:
        ui.navigation.goto(epoch)
