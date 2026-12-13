from signal_processing.tf_image import TfNormStats, TfSettings
from style.colormaps import WAVELET_COLORMAPS
from utilities.overlay_state import get_active_analysis_data


def call_tf_widget(ui, epoch, offset_s):
    if not ui.config[0].get("Wavelet_panel_visible", True):
        return
    general = ui.config[0]
    settings = TfSettings.from_config(
        general,
        channel_index=ui.channel_name_to_idx.get(general.get("Wavelet_channel", ""), 0),
        colormap=general.get("Wavelet_colormap", WAVELET_COLORMAPS[0]),
    )
    norm_stats = TfNormStats(ui.tf_norm_median, ui.tf_norm_iqr, ui.tf_norm_rms,
                             ui.tf_norm_median_linear)
    ui.TFWidget.set_colormap(settings.colormap)
    ui.TFWidget.update_tf(get_active_analysis_data(ui), ui.times, epoch, ui.tf_freqs,
                          norm_stats, settings, ui.tf_cache, offset_s)
