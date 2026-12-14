from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QTimer

from signal_processing.tf_image import TfNormStats, TfSettings
from style.colormaps import WAVELET_COLORMAPS
from utilities.overlay_state import get_active_analysis_data
from widgets.tfWidget import epoch_log_power

# One worker: the neighbours of the displayed epoch, computed while the user looks at
# it. The wavelet convolution spends its time in FFTs, which release the GIL, so the
# prefetch does not slow the panels it is preparing for.
_PREFETCH = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tf-prefetch")
# How long the view has to stand still before neighbours are computed. Long enough
# that stepping through epochs never starts background work, short enough that a
# glance at an epoch prepares the next one.
PREFETCH_DELAY_MS = 180


def _tf_settings(ui):
    general = ui.config[0]
    return TfSettings.from_config(
        general,
        channel_index=ui.channel_name_to_idx.get(general.get("Wavelet_channel", ""), 0),
        colormap=general.get("Wavelet_colormap", WAVELET_COLORMAPS[0]),
    )


def call_tf_widget(ui, epoch, offset_s):
    if not ui.config[0].get("Wavelet_panel_visible", True):
        return
    settings = _tf_settings(ui)
    norm_stats = TfNormStats(ui.tf_norm_median, ui.tf_norm_iqr, ui.tf_norm_rms,
                             ui.tf_norm_median_linear)
    ui.TFWidget.set_colormap(settings.colormap)
    ui.TFWidget.update_tf(get_active_analysis_data(ui), ui.times, epoch, ui.tf_freqs,
                          norm_stats, settings, ui.tf_cache, offset_s)


def prefetch_tf(ui, epoch):
    """Prepare the epochs next to `epoch` for the next arrow key: once the view has
    rested for PREFETCH_DELAY_MS, their wavelet power is computed in the background and
    put in the same cache `call_tf_widget` reads.

    The delay is what keeps the prefetch out of the user's way: while epochs are being
    stepped through, every move cancels it, so no background work competes with the
    panels being painted. Only the epochs themselves are prefetched: a scrolled or
    zoomed window is never cached."""
    timer = getattr(ui, "_tf_prefetch_timer", None)
    if timer is None:
        panel = getattr(ui, "TFWidget", None)
        if panel is None:
            return
        timer = QTimer(panel.graphics)  # dies with the panel it prepares
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: _start_prefetch(ui))
        ui._tf_prefetch_timer = timer
    for pending in getattr(ui, "_tf_prefetch", ()):
        pending.cancel()  # the view moved on: whatever has not started is not wanted
    ui._tf_prefetch_epoch = epoch
    timer.start(PREFETCH_DELAY_MS)


def _start_prefetch(ui):
    """Submit the neighbours of the epoch the view rested on."""
    if not ui.config[0].get("Wavelet_panel_visible", True):
        return
    cache = getattr(ui, "tf_cache", None)
    times = getattr(ui, "times", None)
    if cache is None or times is None:
        return
    if getattr(times, "view_zoom", 1.0) != 1.0:
        return  # a zoomed window is its own key and is never cached: nothing to prepare

    epoch = ui._tf_prefetch_epoch
    settings = _tf_settings(ui)
    data = get_active_analysis_data(ui)
    freqs = ui.tf_freqs
    ui._tf_prefetch = [
        _PREFETCH.submit(epoch_log_power, data, times, n, freqs, settings, cache)
        for n in (epoch + 1, epoch - 1)
        if 0 <= n < len(times) and (n, 0.0, 1.0) not in cache
    ]
