from style.colormaps import SPECTROGRAM_COLORMAPS, get_colormap
from style.plot_style import soften_axes
from PySide6 import QtWidgets
from PySide6.QtCore import QEvent, Qt
from style.roles import set_role
import pyqtgraph as pg
import numpy as np
from .channelPill import ChannelPill
from utilities.clock_time_format import parse_start_time, format_clock_time
from .colorbar_gradient import set_colorbar_gradient
from .stageBadge import STAGE_COLORS

SLOPE_COLOR = STAGE_COLORS["REM"]  # aperiodic slope curve over the spectrogram

INFO_TEXT = (
    "<b>Spectrogram</b><br>"
    "<i>Power per frequency over the whole night</i><br>"
    "One column per epoch of the spectrogram channel (Welch), colour = log10 power "
    "between the configured limits (colour bar on the right); the vertical white line "
    "marks the displayed epoch. Click anywhere to jump to that epoch.<br>"
    f"<span style='color:{SLOPE_COLOR};'>Coloured curve</span>: aperiodic slope "
    "(FLAT, 2\u201324 Hz background of the spectrum), [min max] scaled into the panel; "
    "its values are the ticks on the right axis. Lower (steeper) in deep sleep, "
    "higher in wake and REM."
)


def _scaled_into(values, low, high):
    """[min max] scaling of a curve into the [low high] row range of the image."""
    finite = values[np.isfinite(values)]
    if finite.size == 0:
        return np.full_like(values, (low + high) / 2)
    span = finite.max() - finite.min()
    if span <= 0:
        return np.full_like(values, (low + high) / 2)
    return low + (high - low) * (values - finite.min()) / span


def displayed_power(power, baseline, freqsOI, config):
    """The image the panel draws: log10 Welch power, or the spectrum with its aperiodic
    background removed (log10 power - log10 FLAT baseline, i.e. FLAT's flattened
    spectrum) when `Spectrogram_subtract_aperiodic` is on. Bins FLAT has no baseline
    for (outside 0.3-45 Hz, rejected epochs) are drawn at the lowest drawn value.

    The colour limits are always the configured ones: switching the subtraction on sets
    them to `auto_levels` of the flattened spectrum once (config.apply_changes), and
    every manual edit afterwards stands."""
    log_power = np.log10(power)[:, freqsOI]
    if not config[0].get("Spectrogram_subtract_aperiodic", False) or baseline is None:
        return log_power
    flattened = log_power - np.log10(np.asarray(baseline, dtype=float))[:, freqsOI]
    finite = flattened[np.isfinite(flattened)]
    if finite.size == 0:
        return log_power
    return np.where(np.isfinite(flattened), flattened, finite.min())


def auto_levels(image):
    """[5th, 95th] percentile of a drawn image: the colour limits the subtraction of
    the aperiodic background starts from. None when the image holds nothing finite."""
    finite = np.asarray(image)[np.isfinite(image)]
    if finite.size == 0:
        return None
    low, high = float(np.percentile(finite, 5)), float(np.percentile(finite, 95))
    return [low, max(high, low + 1e-6)]


class SpectogramWidget(QtWidgets.QWidget):
    def __init__(self, centralWidget, app_path):
        super().__init__()  # the widget itself is the resize filter of its graphics view
        # Spectogram widget
        pg.setConfigOptions(imageAxisOrder="row-major")
        self.graphics = pg.GraphicsLayoutWidget(centralWidget)
        self.graphics.setObjectName("spectogram")
        self.graphics.setBackground("w")
        self.axes = self.graphics.addPlot()
        soften_axes(self.axes)

        self.channel_pill = ChannelPill(self.graphics, corner=True)
        self.channel_pill.setParentItem(self.axes.getViewBox())
        self.axes.getViewBox().sigResized.connect(self.channel_pill.refresh)
        self._app_path = app_path

        # Colorbar text labels (created once; _cbar_img is recreated per draw)
        self._cbar_min_label = pg.TextItem(color=(0, 0, 0), anchor=(0.5, 0))
        self._cbar_max_label = pg.TextItem(color=(255, 255, 255), anchor=(0.5, 1))
        self._cbar_min_label.setZValue(11)
        self._cbar_max_label.setZValue(11)
        self._cbar_img = None

        # Info icon in the top-right corner (same control as the hypnogram's)
        self.info = QtWidgets.QLabel("\u24d8", self.graphics)
        set_role(self.info, "info")
        self.info.setToolTip(INFO_TEXT)
        self.info.setToolTipDuration(0)
        self.info.setCursor(Qt.WhatsThisCursor)
        self.info.setStyleSheet("background: transparent;")
        self.info.adjustSize()
        self.graphics.installEventFilter(self)
        self._place_info()

    def _place_info(self):
        self.info.move(self.graphics.width() - self.info.width() - 6, 4)
        self.info.raise_()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Resize:
            self._place_info()
        return False

    def draw_spectogram(self, power, freqs, freqsOI, config, slope=None, baseline=None):
        power = displayed_power(power, baseline, freqsOI, config)
        levels = config[0].get("Spectrogram_power_limits", [-1, 3])
        freqs = freqs[freqsOI]
        times = np.arange(0, power.shape[0]) * config[0]["Epoch_length_s"] / 60 / 60
        self._times = times
        self._slope = slope

        # https://github.com/epeters13/pyqtspecgram/blob/main/src/pyqtspecgram/pyqtspecgram.py
        pg.setConfigOptions(imageAxisOrder="col-major")
        colormap = get_colormap(config[0].get("Spectrogram_colormap", SPECTROGRAM_COLORMAPS[0]), self._app_path)
        self.img = pg.ImageItem()
        self.img.setImage(power)
        self.img.setColorMap(colormap)
        self.img.setLevels(levels)

        # Recreate colorbar ImageItem here so it inherits the current col-major setting
        self._cbar_img = pg.ImageItem()
        self._cbar_img.setColorMap(colormap)
        self._cbar_img.setZValue(10)

        self.axes.clear()
        self.axes.addItem(self.img)
        self.axes.addItem(self._cbar_img)
        self.axes.addItem(self._cbar_min_label)
        self.axes.addItem(self._cbar_max_label)
        self.axes.setLimits(xMin=0, xMax=len(times), yMin=0, yMax=len(freqs))
        # self.axes.setLabel('bottom', "Time", units='min')
        self.axes.setLabel("left", "")

        self.axes.setXRange(0, len(times), padding=0)
        self.axes.setYRange(0, len(freqs), padding=0)

        # y ticks - adaptive based on frequency range (mirrors TFWidget linear logic)
        lo, hi = freqs[0], freqs[-1]
        if hi <= 30:
            step = 5
        elif hi <= 60:
            step = 10
        else:
            step = 20
        first_tick = np.ceil(lo / step) * step if lo > 0 else 0.0
        desired_hz = [f for f in np.arange(first_tick, hi + 1e-6, step) if lo <= f <= hi + 1e-6]
        freq_ticks = [
            (int(np.argmin(np.abs(freqs - hz))), f"{int(round(hz))} Hz")
            for hz in desired_hz
        ]
        self.axes.getAxis("left").setTicks([freq_ticks, []])

        # xticks
        self.adjust_time_axis(config, times)

        # Channel label
        channel_label = config[0].get("Channel_for_spectogram", "")
        self.channel_pill.set_name(channel_label)

        # Colorbar
        n_times = power.shape[0]
        n_freqs = power.shape[1]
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

        # Initialize epoch indicator line
        self.epoch_indicator_line = pg.InfiniteLine(
            pos=1 - 0.5, angle=90, pen=pg.mkPen(color="w", width=1.8)
        )
        self.axes.addItem(self.epoch_indicator_line)

        # Aperiodic slope per epoch, [min max] scaled into the middle of the frequency axis
        if config[0].get("Spectrogram_show_aperiodic_slope", True):
            self._draw_slope(slope, power.shape[0], len(freqs))
        else:
            self.axes.hideAxis("right")

    def _draw_slope(self, slope, n_times, n_freqs):
        """Aperiodic slope curve (FLAT, 2-24 Hz) over the spectrogram, in the REM stage
        colour: lower means a steeper background, as in deep sleep. Its own axis on the
        right carries the whole-numbered slope values, in the same colour."""
        self.axes.hideAxis("right")
        if slope is None or len(slope) != n_times:
            return
        slope = np.asarray(slope, dtype=float)
        if np.all(np.isnan(slope)):
            return
        low, high = n_freqs * 0.1, n_freqs * 0.9
        y = _scaled_into(slope, low, high)
        item = pg.PlotDataItem(np.arange(n_times) + 0.5, y,
                               pen=pg.mkPen(color=SLOPE_COLOR, width=1), connect="finite")
        item.setZValue(5)
        self.axes.addItem(item)
        self._slope_axis_ticks(slope, low, high)

    def _slope_axis_ticks(self, slope, low, high):
        """Right axis: the whole slope values inside the drawn range, at the row the
        curve puts them on (the inverse of the [min max] scaling)."""
        finite = slope[np.isfinite(slope)]
        span = finite.max() - finite.min()
        if span <= 0:
            return
        values = np.arange(np.ceil(finite.min()), np.floor(finite.max()) + 1)
        if not len(values):
            return
        ticks = [(low + (high - low) * (v - finite.min()) / span, f"{int(v)}")
                 for v in values]
        axis = self.axes.getAxis("right")
        axis.setTicks([ticks, []])
        axis.setPen(pg.mkPen(color=SLOPE_COLOR))
        axis.setTextPen(pg.mkPen(color=SLOPE_COLOR))
        self.axes.showAxis("right")

    def adjust_time_axis(self, config, times):
        # xticks
        time_unit = config[0].get("EEG_panel_time_unit", "Seconds")

        if times[-1] >= 4:
            desired_tick_values = np.round(np.arange(0, max(times), 1/60*60), 4)
            unit_format = {'format': '{:.0f}h', 'mult': 1}
        elif times[-1] >= 2:
            desired_tick_values = np.round(np.arange(0, max(times), 1/60*30), 4)
            unit_format = {'format': '{:.1f}h', 'mult': 1}
        elif times[-1] >= 1:
            desired_tick_values = np.round(np.arange(0, max(times), 1/60*15), 4)
            unit_format = {'format': '{:.0f}m', 'mult': 60}
        elif times[-1]*60 > 45:
            desired_tick_values = np.round(np.arange(0, max(times), 1/60*10), 4)
            unit_format = {'format': '{:.0f}m', 'mult': 60}
        elif times[-1]*60 > 30:
            desired_tick_values = np.round(np.arange(0, max(times), 1/60*5), 4)
            unit_format = {'format': '{:.0f}m', 'mult': 60}
        elif times[-1]*60 > 18:
            desired_tick_values = np.round(np.arange(0, max(times), 1/60*3), 4)
            unit_format = {'format': '{:.0f}m', 'mult': 60}
        elif times[-1]*60 > 10:
            desired_tick_values = np.round(np.arange(0, max(times), 1/60*2), 4)
            unit_format = {'format': '{:.0f}m', 'mult': 60}
        else:
            desired_tick_values = np.round(np.arange(0, max(times), 1/60), 4)
            unit_format = {'format': '{:.0f}m', 'mult': 60}

        index_of_desired_tick_values_in_times = np.unique(
            [(np.abs(times - tick_value)).argmin() for tick_value in desired_tick_values]
        )

        if time_unit == "Clock Time":
            start_s = parse_start_time(config[0].get("Recording_start_time", "00:00"))
            ticklabels = [
                (tick, format_clock_time(start_s + label * 3600))
                for tick, label in zip(index_of_desired_tick_values_in_times, desired_tick_values)
            ]
        else:
            ticklabels = [
                (tick, unit_format["format"].format(label * unit_format["mult"]))
                for tick, label in zip(index_of_desired_tick_values_in_times, desired_tick_values)
            ]
            ticklabels = [(hour, label.replace('.0', '')) for hour, label in ticklabels]

        self.axes.getAxis("bottom").setTicks([ticklabels, []])

    def update_time_axis_only(self, config):
        if hasattr(self, '_times'):
            self.adjust_time_axis(config, self._times)        

    def update_epoch_indicator(self, this_epoch):
        self.epoch_indicator_line.setPos(this_epoch + 0.5)

    def coordinates_upon_mousclick(self, event):
        if self.axes.getViewBox().sceneBoundingRect().contains(event.scenePos()):
            mouse_click_coordinates = self.axes.getViewBox().mapSceneToView(event.scenePos())
            x_axis_range = self.axes.getViewBox().viewRange()[0]
            if (
                mouse_click_coordinates.x() >= x_axis_range[0]
                and mouse_click_coordinates.x() < x_axis_range[1]
            ):
                return np.floor(mouse_click_coordinates.x()).astype(int)

    def update_levels_only(self, levels):
        """Fast-path for colorbar limit changes (no spectrogram redraw).

        Updates the color map levels and text labels without recomputing
        the spectrogram or gradient array, unless necessary.
        """
        if self.img is None or self._cbar_img is None:
            return

        # Update image levels
        self.img.setLevels(levels)
        self._cbar_img.setLevels(levels)

        # Update colorbar text labels
        self._cbar_min_label.setText(f"{levels[0]:.1f}")
        self._cbar_max_label.setText(f"{levels[1]:.1f}")

        set_colorbar_gradient(self._cbar_img, levels)
