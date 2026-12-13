


def click_on_hypnogram(event, ui):
    ui.navigation.goto(ui.HypnogramWidget.coordinates_upon_mousclick(
        event, ui.config[0]["Epoch_length_s"]
    ))
    ui.navigation.paint()
