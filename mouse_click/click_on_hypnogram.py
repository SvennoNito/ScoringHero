from utilities.navigation import goto, paint


def click_on_hypnogram(event, ui):
    goto(ui, ui.HypnogramWidget.coordinates_upon_mousclick(
        event, ui.config[0]["Epoch_length_s"]
    ))
    paint(ui)
