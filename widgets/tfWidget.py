import threading

from style.colormaps import WAVELET_COLORMAPS, get_colormap
from style.plot_style import soften_axes
import numpy as np
import pyqtgraph as pg
from PySide6.QtWidgets import QWidget
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont

from signal_processing.compute_morlet_tf import compute_morlet_tf
from signal_processing.tf_image import display_freqs, log_power, tf_image
from utilities.clock_time_format import parse_start_time, format_clock_time
from signal_processing.times_vector import epoch_window
from .channelPill import ChannelPill
from .colorbar_gradient import set_colorbar_gradient

# How much per-epoch wavelet power stays cached. A night has thousands of epochs and
# one of them is a few megabytes, so the cache is bounded by size, not by count: the
# epochs around the one being scored stay, the rest are recomputed when revisited.
TF_CACHE_BYTES = 128 << 20
# The cache is read by the panel and written by the prefetch thread
# (utilities.tf_config_helper): its reordering and eviction must not interleave.
_CACHE_LOCK = threading.Lock()


def epoch_log_power(eeg_data, times_and_indices, epoch, freqs, settings, tf_cache=None,
                    offset_s=0.0):
    """The epoch's log10 Morlet power (n_freqs, n_samples of the extended window), from
    `tf_cache` when it holds it. Pure apart from the cache, so a background prefetch can
    call it for an epoch the panel has not reached yet."""
    zoom = getattr(times_and_indices, "view_zoom", 1.0)
    key = (epoch, round(offset_s, 3), round(zoom, 3))
    if tf_cache is not None:
        with _CACHE_LOCK:
            cached = tf_cache.pop(key, None)  # popped and re-inserted: oldest falls out first
            if cached is not None:
                tf_cache[key] = cached
        if cached is not None:
            return cached

    indices = epoch_window(times_and_indices, epoch, offset_s)[1]
    signal = eeg_data[settings.channel_index][indices].astype(np.float64)
    power = log_power(compute_morlet_tf(
        signal, settings.srate, display_freqs(freqs, settings.freq_scale),
        L2normalize=settings.display_mode == "Z-Standardized Power"))

    if tf_cache is not None and not offset_s and zoom == 1.0:
        with _CACHE_LOCK:
            tf_cache[key] = power
            budget = TF_CACHE_BYTES
            for stale in reversed(list(tf_cache)):  # newest first: the oldest fall out
                budget -= tf_cache[stale].nbytes
                if budget < 0 and stale != key:
                    del tf_cache[stale]
    return power


class TFWidget(QWidget):
    """Time-frequency panel using Morlet wavelets.

    Displays instantaneous power (log10) for a single EEG channel across
    the frequencies defined by ui.tf_freqs, covering the current epoch.
    The extended-epoch signal (including left/right padding) is used for
    the convolution so that edge artefacts are pushed outside the core
    display window.
    """

    def __init__(self, centralWidget, app_path):
        super().__init__()
        pg.setConfigOptions(imageAxisOrder="col-major")
        self.graphics = pg.GraphicsLayoutWidget(centralWidget)
        self.graphics.setObjectName("TFWidget")
        self.graphics.setBackground("w")
        self.graphics.ci.layout.setContentsMargins(0, 0, 0, 0)
        self.graphics.ci.layout.setSpacing(0)

        self.axes = self.graphics.addPlot()
        soften_axes(self.axes)
        self.axes.setLabel("left", "")
        self.axes.setLabel("bottom", "")
        left_ax = self.axes.getAxis("left")
        left_ax.setStyle(showValues=True, tickLength=0)
        left_ax.setWidth(35)
        tick_font = QFont()
        tick_font.setPixelSize(10)
        left_ax.setTickFont(tick_font)
        self.axes.getAxis("bottom").setStyle(tickLength=-8)

        self._app_path = app_path
        self._colormap_name = WAVELET_COLORMAPS[0]
        colormap = get_colormap(self._colormap_name, app_path)
        self.img = pg.ImageItem()
        self.img.setColorMap(colormap)
        self.axes.addItem(self.img)
        self._freq_labels = []  # kept for cleanup; no longer drawn inside the plot
        #self._hz_label = pg.TextItem(text="Hz", color=(150, 150, 150), anchor=(0.5, 0))
        #self._hz_label.setParentItem(left_ax)
        #self._hz_label.setPos(17, 2)
        self._freq_scale = "Logarithmic"  # default frequency scale
        self._freqs_filtered = None  # current filtered frequencies
        self._ref_lines = []  # horizontal reference lines at fixed Hz values
        self._prev_n_times = None  # tracks n_times to detect image size changes

        # Ridge line: black line tracing the frequency with maximum power at each sample
        self._ridge_line = pg.PlotDataItem(pen=pg.mkPen(color=(0, 0, 0), width=3))
        self._ridge_line.setZValue(8)  # above image, below colorbar
        self.axes.addItem(self._ridge_line)

        # self.axes.setLabel("left", "Hz", units=None)
        left_ax = self.axes.getAxis("left")
        # left_ax.setLabel(text="Hz", **{"font-size": "8pt", "color": "#999"})
        # left_ax.setStyle(tickTextOffset=2)        
        #left_ax.label.setFixedWidth(20)   # important: fixed geometry
        # left_ax.setWidth(30)              # keep same as before        

        # Internal colorbar: narrow ImageItem + two TextItem labels
        self._cbar_img = pg.ImageItem()
        self._cbar_img.setColorMap(colormap)
        self._cbar_img.setZValue(10)
        self.axes.addItem(self._cbar_img)
        self._cbar_min_label = pg.TextItem(color=(0, 0, 0), anchor=(0.5, 0))
        self._cbar_max_label = pg.TextItem(color=(0, 0, 0), anchor=(0.5, 1))
        self._cbar_min_label.setZValue(11)
        self._cbar_max_label.setZValue(11)
        self.axes.addItem(self._cbar_min_label)
        self.axes.addItem(self._cbar_max_label)

        # Channel name pill in the top-left corner of the plot
        self.channel_pill = ChannelPill(self.graphics, corner=True)
        self.channel_pill.setParentItem(self.axes.getViewBox())
        self.axes.getViewBox().sigResized.connect(self.channel_pill.refresh)

        # What the drawn image was last built from (see update_tf)
        self._shown_key = None
        self._shown_power = self._shown_freqs = self._shown_norm = None

    def set_colormap(self, name):
        """Color the image and its color bar with the colormap `name` (see style.colormaps)."""
        if name == self._colormap_name:
            return
        self._colormap_name = name
        colormap = get_colormap(name, self._app_path)
        self.img.setColorMap(colormap)
        self._cbar_img.setColorMap(colormap)

    # ------------------------------------------------------------------
    _x_unit_format = {
        "Seconds": {"format": "{:.0f} s", "div": 1},
        "Minutes": {"format": "{:.2f} min", "div": 60},
        "Hours": {"format": "{:.3f} h", "div": 3600},
    }

    # ------------------------------------------------------------------
    def update_tf(self, eeg_data, times_and_indices, this_epoch, freqs, norm_stats,
                  settings, tf_cache=None, offset_s=0.0):
        """Compute Morlet power for this_epoch, turn it into an image and draw it.

        settings : TfSettings
            Everything read from the configuration (signal_processing.tf_image).
        norm_stats : TfNormStats
            Night-wide per-frequency power statistics, on the `freqs` grid.
        tf_cache : dict or None
            Per-epoch cache of the epoch's log10 Morlet power, keyed by
            (epoch, offset, zoom) and owned by the caller, cleared whenever a setting it
            depends on changes. A hit skips the wavelet convolution and the log10; a
            miss computes it and stores it (scrolled or zoomed windows are computed but
            never stored). None disables caching.
        """
        epoch_times = epoch_window(times_and_indices, this_epoch, offset_s)[0]

        zoom = getattr(times_and_indices, "view_zoom", 1.0)
        power_ext = epoch_log_power(eeg_data, times_and_indices, this_epoch, freqs,
                                    settings, tf_cache, offset_s)

        # Nothing that the drawn image depends on changed: the panel is already right.
        # Redraws triggered by unrelated settings would otherwise redo the
        # normalisation and image upload of a full epoch every time. The arrays are
        # compared by identity: their owner rebuilds them (never edits them in place)
        # whenever a setting they depend on changes.
        shown = (this_epoch, offset_s, zoom, settings)
        if (shown == self._shown_key and power_ext is self._shown_power
                and freqs is self._shown_freqs and norm_stats.median is self._shown_norm):
            return
        self._shown_key, self._shown_power = shown, power_ext
        self._shown_freqs, self._shown_norm = freqs, norm_stats.median

        image, freqs_filtered, levels = tf_image(power_ext, freqs, settings, norm_stats)

        # --- ridge: frequency index of max power at each time sample -----
        n_times = image.shape[0]
        if settings.show_ridge:
            ridge_indices = np.argmax(image, axis=1).astype(float)
            self._ridge_line.setData(x=np.arange(n_times), y=ridge_indices + 0.5)
            self._ridge_line.setVisible(True)
        else:
            self._ridge_line.setVisible(False)

        # --- update ImageItem (col-major: first axis = x = time) ------
        self.img.setImage(image)
        self.img.setLevels(levels)
        self.channel_pill.set_name(settings.channel_label)

        # --- axis ticks -----------------------------------------------
        n_freqs = len(freqs_filtered)

        # Time axis: same tick positions and labels as the main signal panel
        t_start, t_end = epoch_times[0], epoch_times[-1]
        tick_step = settings.epoch_length / 5
        # Only ticks inside the window: starting the grid at 0 made late epochs cost more.
        tick_seconds = np.round(np.arange(np.ceil(t_start / tick_step) * tick_step,
                                          t_end, tick_step), 1)
        time_ticks = []
        if settings.time_unit == "Clock Time":
            start_s = parse_start_time(settings.recording_start_time)
            for t in tick_seconds:
                if t_start <= t <= t_end:
                    pos = (t - t_start) / (t_end - t_start) * n_times
                    time_ticks.append((int(pos), format_clock_time(start_s + t)))
        else:
            unit_fmt = self._x_unit_format[settings.time_unit]
            for t in tick_seconds:
                if t_start <= t <= t_end:
                    pos = (t - t_start) / (t_end - t_start) * n_times
                    time_ticks.append((int(pos), unit_fmt["format"].format(t / unit_fmt["div"])))
        self.axes.getAxis("bottom").setTicks([time_ticks])

        freqs_changed = (
            self._freqs_filtered is None
            or len(freqs_filtered) != len(self._freqs_filtered)
            or not np.array_equal(freqs_filtered, self._freqs_filtered)
            or self._freq_scale != settings.freq_scale
            or self._prev_n_times != n_times
        )
        self._freq_scale = settings.freq_scale
        self._freqs_filtered = freqs_filtered
        self._prev_n_times = n_times

        if freqs_changed:
            self._update_freq_decorations(freqs_filtered, settings.freq_scale, n_times, n_freqs)

        # --- internal colorbar -------------------------------------------
        cbar_width = max(1, int(n_times * 0.012))
        cbar_margin = n_freqs * 0.15
        cbar_y = cbar_margin
        cbar_height = n_freqs - 2 * cbar_margin
        cbar_x = n_times - cbar_width - max(1, int(n_times * 0.005))
        gradient = np.linspace(levels[0], levels[1], max(2, int(cbar_height))).reshape(-1, 1)
        gradient = np.repeat(gradient, cbar_width, axis=1)
        self._cbar_img.setImage(gradient.T)
        self._cbar_img.setLevels(levels)
        self._cbar_img.setRect(cbar_x, cbar_y, cbar_width, cbar_height)
        self._cbar_min_label.setText(f"{levels[0]:.1f}")
        self._cbar_max_label.setText(f"{levels[1]:.1f}")
        cbar_center_x = cbar_x + cbar_width / 2
        self._cbar_min_label.setPos(cbar_center_x, cbar_y)
        self._cbar_max_label.setPos(cbar_center_x, cbar_y + cbar_height)

    # ------------------------------------------------------------------
    def _update_freq_decorations(self, freqs_filtered, freq_scale, n_times, n_freqs):
        """Rebuild freq labels and ref lines. Only called when the frequency axis changes."""
        for lbl in self._freq_labels:
            self.axes.removeItem(lbl)
        self._freq_labels = []
        for line in self._ref_lines:
            self.axes.removeItem(line)
        self._ref_lines = []

        hi = freqs_filtered[-1]
        if freq_scale == "Logarithmic":
            desired_hz = [1.0, 2.0, 4.0, 8.0, 16.0, 32.0, 64.0, 128.0, 256.0]
        elif hi <= 30:
            desired_hz = [5.0, 10.0, 15.0, 20.0, 25.0, 30.0]
        else:
            desired_hz = list(np.arange(10.0, hi + 1, 10.0))
            desired_hz = [f for f in desired_hz if f <= hi]

        freq_ticks = []
        ref_pen = pg.mkPen(color=(255, 255, 255, 160), width=1.0,
                           style=Qt.PenStyle.DotLine)
        for f in desired_hz:
            if freqs_filtered[0] <= f <= freqs_filtered[-1]:
                idx = int(np.argmin(np.abs(freqs_filtered - f)))
                freq_ticks.append((idx, f"{f:g}Hz"))
                ref_idx = float(np.interp(f, freqs_filtered, np.arange(n_freqs)))
                line = pg.InfiniteLine(pos=ref_idx, angle=0, pen=ref_pen)
                line.setZValue(9)
                self.axes.addItem(line)
                self._ref_lines.append(line)
        self.axes.getAxis("left").setTicks([freq_ticks])
        self.axes.setXRange(0, n_times, padding=0)
        self.axes.setYRange(0, n_freqs, padding=0)

    def update_levels_only(self, levels):
        """Fast-path for colorbar limit changes: no Morlet recompute."""
        if self._cbar_img.image is None:
            return
        levels = list(levels)
        self.img.setLevels(levels)
        self._cbar_img.setLevels(levels)
        set_colorbar_gradient(self._cbar_img, levels)
        self._cbar_min_label.setText(f"{levels[0]:.1f}")
        self._cbar_max_label.setText(f"{levels[1]:.1f}")
