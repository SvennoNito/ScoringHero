from style.colormaps import WAVELET_COLORMAPS, get_colormap
from style.plot_style import soften_axes
import numpy as np
import pyqtgraph as pg
from PySide6.QtWidgets import QWidget
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont

from signal_processing.compute_morlet_tf import compute_morlet_tf
from utilities.clock_time_format import parse_start_time, format_clock_time
from signal_processing.times_vector import epoch_window
from .channelPill import ChannelPill
from .colorbar_gradient import set_colorbar_gradient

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

        # What the drawn image was last built from (see _render)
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

    _default_levels = {
        "Raw Power": [-1, 3],
        "L2-Normalized Power": [-1, 3],
        "Z-Standardized Power": [-3, 3],
        "dB (median baseline)": [0, 20],
    }

    def _render(self, eeg_data, times_and_indices, this_epoch, srate, freqs,
                norm_median, norm_iqr, norm_rms, norm_median_linear=None, display_mode="Z-scored Power",
                freq_scale="Logarithmic", freq_limits=None,
                time_unit="Seconds", epoch_length=30, tf_channel_idx=0, channel_label="",
                power_limits=None, show_ridge=False, recording_start_time="00:00", tf_cache=None,
                offset_s=0.0):
        """Compute Morlet power for this_epoch and update the ImageItem.

        tf_cache : dict or None
            Per-epoch cache of the raw Morlet power (keyed by epoch index), owned by the
            caller and cleared whenever a setting it depends on changes. A hit skips the
            wavelet convolution; a miss computes it and stores the result. None disables
            caching (always computes).

        Parameters
        ----------
        display_mode : str
            How to display the time-frequency power:
            - "Raw Power": log10(power) as-is
            - "Normalized Power": L2-normalized log10(power)
            - "Z-scored Power": robust z-score using night-wide median/IQR
        freq_scale : str
            Frequency axis scale: "Logarithmic" or "Linear"
        freq_limits : list or None
            Frequency limits [min_hz, max_hz] to display. If None, use full range.
        """
        epoch_times, epoch_indices, _ = epoch_window(times_and_indices, this_epoch, offset_s)

        # --- generate frequency grid based on scale preference ----------
        if freq_scale == "Logarithmic":
            freqs_for_compute = freqs  # already geomspace (wavelet normalisation)
            norm_med = norm_median
            norm_iq = norm_iqr
        else:
            # Linear-spaced grid over the same range
            freqs_for_compute = np.linspace(freqs[0], freqs[-1], len(freqs))
            # Re-interpolate normalization stats onto the new linear grid
            norm_med = np.interp(freqs_for_compute, freqs, norm_median)
            norm_iq = np.interp(freqs_for_compute, freqs, norm_iqr)
            norm_rms = np.interp(freqs_for_compute, freqs, norm_rms)
            if norm_median_linear is not None:
                norm_median_linear = np.interp(freqs_for_compute, freqs, norm_median_linear)

        # --- compute power on the full extended epoch signal, reusing a cached
        # result for this epoch when the caller's cache still holds one. A scrolled
        # window (offset_s) is its own key, so continuous scrolling neither reads nor
        # overwrites the epoch's own entry ------------------------------------
        cache_key = this_epoch if not offset_s else (this_epoch, round(offset_s, 3))
        if tf_cache is not None and cache_key in tf_cache:
            power_ext = tf_cache[cache_key]
        else:
            signal    = eeg_data[tf_channel_idx][epoch_indices].astype(np.float64)
            # normalize = display_mode in ("L2-Normalized Power", "Z-Standardized Power")
            normalize = display_mode in ("Z-Standardized Power")
            power_ext = compute_morlet_tf(signal, srate, freqs_for_compute,
                                          L2normalize=normalize)  # (n_freqs, n_ext)
            if tf_cache is not None and not offset_s:
                tf_cache[cache_key] = power_ext

        # Nothing that the drawn image depends on changed: the panel is already right.
        # Redraws triggered by unrelated settings would otherwise redo the log10,
        # normalisation and image upload of a full epoch every time.
        shown = (this_epoch, offset_s, display_mode, freq_scale, tuple(freq_limits or ()),
                 tuple(power_limits or ()), show_ridge, time_unit, epoch_length,
                 channel_label, recording_start_time)
        if (shown == self._shown_key and power_ext is self._shown_power
                and freqs is self._shown_freqs and norm_median is self._shown_norm):
            return
        self._shown_key, self._shown_power = shown, power_ext
        self._shown_freqs, self._shown_norm = freqs, norm_median

        # --- log10 power (always, regardless of frequency axis scale) --
        power_transformed = np.log10(np.maximum(power_ext, 1e-30))

        # --- apply display mode normalization -------------------------
        if display_mode == "Raw Power":
            power_display = power_transformed

        elif display_mode == "L2-Normalized Power":
            power_display = power_transformed / norm_rms[:, np.newaxis]

        elif display_mode == "Z-Standardized Power":
            # robust z-score using night-wide log-power median/IQR per frequency
            power_display = (power_transformed - norm_med[:, np.newaxis]) / norm_iq[:, np.newaxis]

        elif display_mode == "dB (median baseline)":
            # dB relative to median baseline: 10 * log10(power / baseline)
            # = 10 * (log10(power) - log10(baseline))
            baseline_log = np.log10(np.maximum(norm_median_linear, 1e-30))
            power_display = 10 * (power_transformed - baseline_log[:, np.newaxis])

        else:
            power_display = power_transformed

        # --- resolve color levels (from config or default per display mode) ---
        if power_limits and display_mode in power_limits:
            levels = list(power_limits[display_mode])
        else:
            levels = list(self._default_levels.get(display_mode, [-1, 3]))

        # --- filter to frequency limits if specified -------------------
        if freq_limits is not None:
            freq_min, freq_max = freq_limits
            mask = (freqs_for_compute >= freq_min) & (freqs_for_compute <= freq_max)
            freqs_filtered = freqs_for_compute[mask]
            power_display = power_display[mask, :]
        else:
            freqs_filtered = freqs_for_compute

        # --- ridge: frequency index of max power at each time sample -----
        n_times = power_display.shape[1]
        if show_ridge:
            ridge_indices = np.argmax(power_display, axis=0).astype(float)
            self._ridge_line.setData(x=np.arange(n_times), y=ridge_indices + 0.5)
            self._ridge_line.setVisible(True)
        else:
            self._ridge_line.setVisible(False)

        # --- update ImageItem (col-major: first axis = x = time) ------
        # Transpose so shape becomes (n_ext, n_freqs): x=time, y=freq.
        self.img.setImage(power_display.T)
        self.img.setLevels(levels)
        self.channel_pill.set_name(channel_label)

        # --- axis ticks -----------------------------------------------
        n_freqs = len(freqs_filtered)

        # Time axis: same tick positions and labels as the main signal panel
        t_start, t_end = epoch_times[0], epoch_times[-1]
        tick_step = epoch_length / 5
        # Only ticks inside the window: starting the grid at 0 made late epochs cost more.
        tick_seconds = np.round(np.arange(np.ceil(t_start / tick_step) * tick_step,
                                          t_end, tick_step), 1)
        time_ticks = []
        if time_unit == "Clock Time":
            start_s = parse_start_time(recording_start_time)
            for t in tick_seconds:
                if t_start <= t <= t_end:
                    pos = (t - t_start) / (t_end - t_start) * n_times
                    time_ticks.append((int(pos), format_clock_time(start_s + t)))
        else:
            unit_fmt = self._x_unit_format[time_unit]
            for t in tick_seconds:
                if t_start <= t <= t_end:
                    pos = (t - t_start) / (t_end - t_start) * n_times
                    time_ticks.append((int(pos), unit_fmt["format"].format(t / unit_fmt["div"])))
        self.axes.getAxis("bottom").setTicks([time_ticks])

        freqs_changed = (
            self._freqs_filtered is None
            or len(freqs_filtered) != len(self._freqs_filtered)
            or not np.array_equal(freqs_filtered, self._freqs_filtered)
            or self._freq_scale != freq_scale
            or self._prev_n_times != n_times
        )
        self._freq_scale = freq_scale
        self._freqs_filtered = freqs_filtered
        self._prev_n_times = n_times

        if freqs_changed:
            self._update_freq_decorations(freqs_filtered, freq_scale, n_times, n_freqs)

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

    # ------------------------------------------------------------------
    def update_tf(self, eeg_data, times_and_indices, this_epoch, srate, freqs,
                  norm_median, norm_iqr, norm_rms, norm_median_linear=None, display_mode="Z-scored Power",
                  freq_scale="Logarithmic", freq_limits=None,
                  time_unit="Seconds", epoch_length=30, tf_channel_idx=0, channel_label="",
                  power_limits=None, show_ridge=False, recording_start_time="00:00", tf_cache=None,
                  offset_s=0.0):
        """Update the TF panel for the displayed epoch (called from redraw_gui / refresh_gui)."""
        self._render(eeg_data, times_and_indices, this_epoch, srate, freqs,
                     norm_median, norm_iqr, norm_rms, norm_median_linear, display_mode, freq_scale, freq_limits,
                     time_unit, epoch_length, tf_channel_idx, channel_label, power_limits, show_ridge,
                     recording_start_time, tf_cache, offset_s)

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
