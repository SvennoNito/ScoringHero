from signal_processing.periodogram import periodogram_display
from signal_processing.welch_psd import welch_psd

def compute_periodogram(ui, data, times):

    # Compute power (half-overlapping Hann segments of up to 2 s, as scipy's welch
    # defaults do, over the whole selection when it is shorter than that)
    srate = ui.config[0]["Sampling_rate_hz"]
    freqs, power = welch_psd(data, srate, min(len(data), 2 * srate))

    # Trim to the frequencies of interest and apply the display mode
    freqs, power = periodogram_display(
        power,
        freqs,
        ui.config[0]["Periodogram_limit_hz"][0],
        ui.config[0]["Periodogram_limit_hz"][1],
        ui.config[0].get("Periodogram_display_mode", "1/f Removed"),
    )

    # Also store selected data in ui
    ui.PaintEventWidget.selected_data = (data, times)
    return freqs, power
