from PySide6.QtWidgets import QWidget, QGraphicsRectItem
from PySide6.QtCore import Signal, Qt
from PySide6.QtGui import QFont, QColor, QBrush, QPen
import pyqtgraph as pg
import numpy as np
from utilities.clock_time_format import parse_start_time, format_clock_time
from utilities.format_amplitude import format_amplitude
from signal_processing import *
from signal_processing.times_vector import epoch_window
from style.plot_style import soften_axes
from .channelPill import ChannelPill


class SignalWidget(QWidget):
    changesMade = Signal()

    def __init__(self, centralWidget):
        super().__init__()

        # Plot axes
        self.axes = pg.PlotWidget(centralWidget)
        self.axes.setObjectName("SignalWidget")
        self.axes.setBackground((0, 0, 0, 0))
        self.axes.getAxis("left").setTicks([])
        soften_axes(self.axes)
        self.axes.showGrid(x=True, y=True, alpha=1)
        self.written_channel_labels = []
        # Full-rate data of the traces currently shown, for redrawing them at the new
        # detail level when the panel is resized (see _set_trace).
        self._traces = []
        self._px = None  # pixel columns of the panel (see _panel_px)
        self._edges_key, self._edges = None, None  # decimation column edges (see _decimate)
        self.axes.getViewBox().sigResized.connect(self._on_resized)
        # self.setWindowFlags(Qt.FramelessWindowHint)
        # self.setAttribute(Qt.WA_TranslucentBackground)

        self.channelColorPalette = {
            "Black": (0, 0, 0),
            "Blue": (100, 149, 237),
            "Magenta": (233, 30, 99),
            "Green": (0, 128, 64),
            "Orange": (255, 140, 0),
            "Cyan": (0, 200, 200),
        }

        self.x_unit_format = {
            "Seconds": {"format": "{:.0f} s", "div": 1},
            "Minutes": {"format": "{:.2f} min", "div": 60},
            "Hours": {"format": "{:.3f} h", "div": 3600},
        }        

        self.pen_amplines = pg.mkPen(color=(0, 0, 0, 80), style=Qt.DotLine)
        self.pen_border = pg.mkPen(color=(0, 0, 0), style=Qt.DashLine, width=5)
        self.pen_grid_1s = pg.mkPen(color=(25, 25, 25, 15), style=Qt.DashLine)
        self.pen_zeroline = pg.mkPen(color=(25, 25, 25, 15), style=Qt.DashLine)
        self.pen_grid = pg.mkPen(color=(100, 149, 237), style=Qt.DotLine)
        self.transparent_numbers = pg.mkPen(color=(255, 255, 255, 0))

        # Create a pen with a custom dash pattern
        self.penCustomDash = pg.mkPen(color=(0, 0, 0, 80), width=1)
        self.penCustomDash.setStyle(Qt.CustomDashLine)
        self.penCustomDash.setDashPattern([10, 30])  # Example: 10 pixels dash, 5 pixels gap

        self._center_line = None
        self.event_boxes = []
        self._pen_cache = {}

        # Plot items that live as long as the widget; draw_signal only resizes these
        # pools and refills the items (see _resize_pool).
        self.drawn_signals = []
        self.drawn_overlay_signals = []
        self.drawn_zerolines = []
        self.amplitude_lines = []
        self.dark_area = []
        self.grid_item = None
        self.text_period = self._annotation_text(anchor=(0.1, 0.2))
        self.text_amplitude_box = self._annotation_text(anchor=(0.1, 0.9))
        self.text_amplitude_box.setRotation(270)
        self.text_amplitude_signal = self._annotation_text(anchor=(0.1, 0.9))

    def _annotation_text(self, anchor):
        """Empty green text item for the rectangle measurements, on top of the traces."""
        item = pg.TextItem(text="", color=(10, 100, 10), anchor=anchor)
        font = QFont()
        font.setPixelSize(12)
        item.setFont(font)
        item.setZValue(20)
        self.axes.addItem(item)
        return item

    def _channel_pen(self, color_name, width):
        """Pen per (colour, width); rebuilding one per channel per epoch is wasted work."""
        key = (color_name, width)
        pen = self._pen_cache.get(key)
        if pen is None:
            pen = pg.mkPen(color=self.channelColorPalette[color_name], width=width)
            self._pen_cache[key] = pen
        return pen

    def _on_resized(self):
        for pill in self.written_channel_labels:
            pill.refresh()
        self._px = None  # the panel's pixel columns, and with them the decimation, changed
        # The panel got wider or narrower: the traces are decimated to its pixel
        # columns, so they are pushed again at the new width.
        for item, times, values, width in self._traces:
            item.setData(*self._decimate(times, values, width))

    def _panel_px(self):
        """Pixel columns the traces have to fill. Cached: every trace of every epoch
        asks for it, and it only changes when the panel is resized."""
        if self._px is None:
            # Device pixels: on a scaled display a logical pixel is several screen pixels.
            dpr = self.axes.devicePixelRatioF()
            self._px = max(1, int(self.axes.getViewBox().width() * dpr))
        return self._px

    def _column_edges(self, n, px):
        """First sample index of each column, for `n` samples. The channels of an epoch
        share one window, so this is built once per epoch, not once per channel."""
        if self._edges_key != (n, px):
            self._edges_key = (n, px)
            self._edges = np.unique((np.arange(px) * (n / px)).astype(np.intp))
        return self._edges

    def _decimate(self, times, values, pen_width=1):
        """`times, values` reduced to the minimum and the maximum of the samples falling
        into each column of the panel. The drawn line covers the same pixels the
        full-rate trace would: peak-to-peak amplitude is preserved exactly, which plain
        subsampling would not do (a peak can move by at most one column). Below four
        samples per column the data is passed through unchanged: a zoomed-in view stays
        exact, and at low rates the min/max lookup costs more than the segments it saves
        (measured break-even ~3 samples per column).

        A column is as wide as the pen: a line drawn `pen_width` pixels wide cannot show
        detail finer than that, and every segment costs the same to stroke, so a wider
        pen is given proportionally fewer of them."""
        px = max(1, int(self._panel_px() / max(1, round(pen_width))))
        # NaN (gaps) defeats the min/max lookup below; such traces are drawn full-rate.
        if len(values) < 4 * px or np.isnan(values).any():
            return times, values
        # Column edges, so the last column keeps the samples a fixed block size would
        # drop at the end of the window.
        edges = self._column_edges(len(values), px)
        # Each column keeps its minimum and maximum at the samples they occur at, in
        # time order: drawing both at the column start, min first, turns every column
        # into a vertical bar and the trace into a sawtooth (spindles become a smear).
        cols = np.arange(len(edges))
        col = np.repeat(cols, np.diff(np.append(edges, len(values))))
        ilo = self._first_at(values == np.minimum.reduceat(values, edges)[col], col, cols)
        ihi = self._first_at(values == np.maximum.reduceat(values, edges)[col], col, cols)
        idx = np.empty(2 * len(edges), dtype=np.intp)
        idx[0::2] = np.minimum(ilo, ihi)
        idx[1::2] = np.maximum(ilo, ihi)
        if idx[-1] != len(values) - 1:  # the trace spans the whole window
            idx = np.append(idx, len(values) - 1)
        return times[idx], values[idx]

    @staticmethod
    def _first_at(mask, col, cols):
        """Index of the first True of `mask` in each column."""
        pos = np.flatnonzero(mask)
        return pos[np.searchsorted(col[pos], cols)]

    def _set_trace(self, item, times, values, pen):
        """Show `values` on `item`, decimated to the panel's pixel columns, and keep the
        full-rate copy for the next resize. The pen is handed over only when it is not
        the one the curve already draws with: setting it rebuilds the curve's pen and
        invalidates it, which an epoch change has no reason to do."""
        width = pen.widthF()
        self._traces.append((item, times, values, width))
        tt, vv = self._decimate(times, values, width)
        if item.opts.get("pen") is pen:
            item.setData(tt, vv)
        else:
            item.setData(tt, vv, pen=pen)

    def draw_events(self, events, span):
        """Show a box, positioned and coloured, for every event of `events` that overlaps
        the displayed time span (start, end) in seconds; existing boxes are repositioned,
        recoloured and shown or hidden in place, new ones made only when more are needed
        than exist."""
        spans = events.events_in_range(*span)
        while len(self.event_boxes) < len(spans):
            box = pg.LinearRegionItem(pen=pg.mkPen(color=(0, 0, 0), width=3))
            self.axes.addItem(box)
            self.event_boxes.append(box)
        for box, (slot, start, end) in zip(self.event_boxes, spans):
            box.setBrush(events.colour(slot))
            box.setRegion([start, end])
            box.update()
            box.setVisible(True)
        for box in self.event_boxes[len(spans):]:
            box.setVisible(False)

    def _overlay_pen(self, config, visible_counter):
        return pg.mkPen(color=(95, 110, 145), width=config[1][visible_counter]["Line_width"])

    def _standardize_or_scale(self, data, config, visible_counter, chan_y_offset, z_standardize):
        chan = config[1][visible_counter]
        if chan["Subtract_median"]:
            data = data - np.median(data)
        if z_standardize:
            median_val = np.median(data)
            q75, q25 = np.percentile(data, [75, 25])
            iqr = q75 - q25
            if iqr > 0:
                data = (data - median_val) / iqr
            else:
                data = data - median_val
        return data * chan["Scaling_factor"] / 100 + chan["Vertical_shift"] - chan_y_offset

    def _place_amplitude_lines(self, config, chan_counter, chan, chan_y_offset, z_standardize):
        """The two reference lines of one channel: at z = +/-3 when standardized, else at
        +/- the reference amplitude. Both scale with the channel's scaling factor, so the
        wheel over the panel has to move them too (utilities.wheel_scaling)."""
        if z_standardize:
            half = 3 * chan["Scaling_factor"] / 100
        else:
            half = config[0]["Reference_amplitude_line_muV"] * chan["Scaling_factor"] / 100
        baseline = chan["Vertical_shift"] - chan_y_offset
        self.amplitude_lines[2 * chan_counter].setPos(baseline + half)
        self.amplitude_lines[2 * chan_counter + 1].setPos(baseline - half)

    def _set_left_axis_ticks(self, config, first_visible, z_standardize, show_amplitude_lines):
        """µV (or z) tick labels on the left axis, for the first visible channel."""
        left_axis = self.axes.getAxis("left")
        base = config[1][first_visible]["Vertical_shift"]
        scaling = config[1][first_visible]["Scaling_factor"]
        if z_standardize:
            half, label = 3 * scaling / 100, "3"
        else:
            ref_amp = config[0]["Reference_amplitude_line_muV"]
            half, label = ref_amp * scaling / 100, str(format_amplitude(ref_amp))
        if show_amplitude_lines:
            left_axis.setTicks([[(base + half, f"+{label}"), (base, "0"), (base - half, f"-{label}")]])
        else:
            left_axis.setTicks([[(base, "0")]])
        tick_font = QFont()
        tick_font.setPixelSize(10)
        left_axis.setTickFont(tick_font)
        left_axis.setStyle(tickTextOffset=2, tickLength=0)
        left_axis.setWidth(35)

    def _resize_pool(self, pool, needed, factory, **add_kwargs):
        """Grow or shrink a list of plot items to `needed`, adding new ones to the plot
        and taking surplus ones off it. A redraw then reuses the items already there
        instead of destroying and rebuilding every curve, line and label, which is what
        makes applying a configuration change feel instant."""
        while len(pool) < needed:
            item = factory()
            self.axes.addItem(item, **add_kwargs)
            pool.append(item)
        while len(pool) > needed:
            self.axes.removeItem(pool.pop())
        return pool

    def _new_zero_line(self):
        line = pg.InfiniteLine(angle=0, pen=self.pen_zeroline)
        line.setZValue(-10)
        return line

    def _new_dark_area(self):
        area = QGraphicsRectItem()
        area.setBrush(QBrush(QColor(0, 0, 0, 35)))
        area.setPen(QPen(Qt.NoPen))
        return area

    def draw_signal(self, config, eeg_data, times_and_indices, this_epoch, eeg_data_overlay=None,
                    offset_s=0.0):
        """Draw the epoch with the current configuration: everything that can change
        without changing the set of items (data, colours, positions, axis ranges) is
        set in place; items are only created or dropped when their number changes.
        `offset_s` scrolls the displayed window away from the epoch (see utilities.navigation)."""
        # Indices of visible channels
        index_visible_chans = [
            counter for counter, info in enumerate(config[1]) if info["Display_on_screen"]
        ]
        numchans_visible = len(index_visible_chans)

        ## Extract times vector
        times, index_times, borders = epoch_window(times_and_indices, this_epoch, offset_s)

        stack = config[0].get("Stack_channels", False)
        z_standardize = config[0].get("Robust_z_standardize", False)
        show_zero_lines = config[0].get("Show_zero_lines", True)
        show_amplitude_lines = config[0].get("Show_amplitude_lines", True)

        self._traces = []
        # PlotCurveItem, not PlotDataItem: the traces are plain lines, already decimated
        # to the panel's pixel columns (see _decimate). PlotDataItem's downsampling,
        # symbol and data-bounds layer would be run for every channel of every epoch.
        self._resize_pool(self.drawn_signals, numchans_visible, pg.PlotCurveItem)
        self._resize_pool(self.drawn_overlay_signals,
                          numchans_visible if eeg_data_overlay is not None else 0,
                          pg.PlotCurveItem)
        self._resize_pool(self.drawn_zerolines,
                          numchans_visible if show_zero_lines else 0, self._new_zero_line)
        self._resize_pool(self.amplitude_lines,
                          2 * numchans_visible if show_amplitude_lines else 0,
                          lambda: pg.InfiniteLine(angle=0, pen=self.pen_amplines))
        self._resize_pool(self.written_channel_labels, numchans_visible,
                          lambda: ChannelPill(self.axes), ignoreBounds=True)
        if numchans_visible == 0:
            return
        for chan_counter, visible_counter in enumerate(index_visible_chans):
            chan = config[1][visible_counter]
            pen = self._channel_pen(chan["Channel_color"], chan["Line_width"])

            # Extract data (re-referencing and flip are already baked into eeg_data)
            data = eeg_data[visible_counter][index_times]

            if stack:
                chan_y_offset = 0
            elif z_standardize:
                chan_y_offset = 8 * chan_counter
            else:
                chan_y_offset = config[0]["Distance_between_channels_muV"] * numchans_visible * chan_counter

            # Zero line at this channel's actual baseline (vertical shift minus its offset)
            if show_zero_lines:
                self.drawn_zerolines[chan_counter].setPos(chan["Vertical_shift"] - chan_y_offset)

            # Plot EEG
            self._set_trace(
                self.drawn_signals[chan_counter],
                times,
                self._standardize_or_scale(data, config, visible_counter, chan_y_offset, z_standardize),
                pen,
            )

            # Plot overlay comparison signal on top of the same channel, if loaded
            if eeg_data_overlay is not None:
                overlay_data = eeg_data_overlay[visible_counter][index_times]
                self._set_trace(
                    self.drawn_overlay_signals[chan_counter],
                    times,
                    self._standardize_or_scale(overlay_data, config, visible_counter, chan_y_offset, z_standardize),
                    self._overlay_pen(config, visible_counter),
                )

            # Amplitude lines: at z = +/-3 when standardized, else at +/- the reference amplitude
            if show_amplitude_lines:
                self._place_amplitude_lines(config, chan_counter, chan, chan_y_offset, z_standardize)

            # Channel label
            channel_label = self.written_channel_labels[chan_counter]
            channel_label.set_name(chan["Channel_name"])
            channel_label.setPos(times[0], 0 - chan_y_offset)
        # µV tick labels on left axis for the first visible channel
        self._set_left_axis_ticks(config, index_visible_chans[0], z_standardize,
                                  show_amplitude_lines)

        # Draw background and adjust axes
        self.adjust_time_axis(config, times)
        if z_standardize and stack:
            self.axes.setYRange(-6, 6, padding=0)
        elif z_standardize:
            self.axes.setYRange(
                -8 * chan_counter - 6,
                6,
                padding=0,
            )
        elif stack:
            ref_amp = config[0]["Reference_amplitude_line_muV"] * config[1][index_visible_chans[0]]["Scaling_factor"] / 100
            y_half = max(ref_amp * 2, 40)
            self.axes.setYRange(-y_half, y_half, padding=0)
        else:
            self.axes.setYRange(
                -config[0]["Distance_between_channels_muV"]
                * (chan_counter)
                * (numchans_visible)
                - 40 - 12*numchans_visible,
                + 40 + 12*numchans_visible,
                padding=0,
            )

        # Add grid lines using pg.GridItem (1 s vertical ticks only; zero lines handle the y axis); gated by the Vertical grid config toggle.
        # setTickSpacing(y=[]) can't express "no y ticks": `[] or default` in its implementation falls back to the
        # default spacing, so the empty y spacing is set directly on opts instead.
        show_vertical_grid = config[0].get("Show_vertical_grid", True)
        if show_vertical_grid and self.grid_item is None:
            grid_item = pg.GridItem()
            grid_item.opts["tickSpacing"] = ([1], [])
            grid_item.grid_depth = max(len(s) for s in grid_item.opts["tickSpacing"])
            grid_item.picture = None
            grid_item.update()
            grid_item.setTextPen(self.transparent_numbers)
            self.axes.addItem(grid_item)
            self.grid_item = grid_item
        elif not show_vertical_grid and self.grid_item is not None:
            self.axes.removeItem(self.grid_item)
            self.grid_item = None
        self.axes.showGrid(x=show_vertical_grid, y=False)

        # Darker areas on both sides: the epoch's extension, which scrolls with the epoch
        self._resize_pool(self.dark_area, 2, self._new_dark_area)
        self._place_dark_areas(config, borders, this_epoch, len(times_and_indices), offset_s)

        # Thicker vertical line in the middle
        self.divide_center_line(borders)

    def update_signal(self, config, eeg_data, times_and_indices, this_epoch, eeg_data_overlay=None,
                      offset_s=0.0):
        # Indices of visible channels
        index_visible_chans = [
            counter for counter, info in enumerate(config[1]) if info["Display_on_screen"]
        ]
        numchans_visible = len(index_visible_chans)

        # Extract times and indices
        times, index_times, borders = epoch_window(times_and_indices, this_epoch, offset_s)

        # Thicker vertical line in the middle
        self.divide_center_line(borders)

        stack = config[0].get("Stack_channels", False)
        z_standardize = config[0].get("Robust_z_standardize", False)

        has_overlay = eeg_data_overlay is not None and len(self.drawn_overlay_signals) == numchans_visible
        self._traces = []

        for chan_counter, visible_counter in enumerate(index_visible_chans):
            pen = self._channel_pen(
                config[1][visible_counter]["Channel_color"],
                config[1][visible_counter]["Line_width"],
            )

            # Extract data (re-referencing and flip are already baked into eeg_data)
            data = eeg_data[visible_counter][index_times]

            if stack:
                chan_y_offset = 0
            elif z_standardize:
                chan_y_offset = 8 * chan_counter
            else:
                chan_y_offset = config[0]["Distance_between_channels_muV"] * numchans_visible * chan_counter

            # Update zero line position (baseline may change with vertical shift/offset); skipped when zero lines are off
            if self.drawn_zerolines:
                self.drawn_zerolines[chan_counter].setPos(
                    config[1][visible_counter]["Vertical_shift"] - chan_y_offset
                )

            # Update signal
            self._set_trace(
                self.drawn_signals[chan_counter],
                times,
                self._standardize_or_scale(data, config, visible_counter, chan_y_offset, z_standardize),
                pen,
            )

            # Update overlay comparison signal
            if has_overlay:
                overlay_data = eeg_data_overlay[visible_counter][index_times]
                self._set_trace(
                    self.drawn_overlay_signals[chan_counter],
                    times,
                    self._standardize_or_scale(overlay_data, config, visible_counter, chan_y_offset, z_standardize),
                    self._overlay_pen(config, visible_counter),
                )

            # Amplitude lines follow the scaling factor (the wheel changes it without a rebuild)
            if self.amplitude_lines:
                self._place_amplitude_lines(config, chan_counter, config[1][visible_counter],
                                            chan_y_offset, z_standardize)

            # Update position of label
            self.written_channel_labels[chan_counter].setPos(
                times[0],
                0 - chan_y_offset,
            )

        if numchans_visible:
            self._set_left_axis_ticks(config, index_visible_chans[0], z_standardize,
                                      bool(self.amplitude_lines))

        # Draw background and adjust axes
        self.adjust_time_axis(config, times)

        # Adjust dark areas
        self._place_dark_areas(config, borders, this_epoch, len(times_and_indices), offset_s)

    def _place_dark_areas(self, config, borders, this_epoch, n_epochs, offset_s=0.0):
        """Shade the display extension left and right of the epoch, except at the
        recording's ends where there is none. A dragged view (`offset_s`) shows no
        shading at all: the extension belongs to the epoch the view left behind, and it
        comes back when the view snaps onto the epoch grid again."""
        if offset_s:
            for area in self.dark_area:
                area.setVisible(False)
            return
        bottom, top = self.axes.viewRange()[1]
        left = config[0]["Extension_epoch_s"][0] if this_epoch > 0 else 0
        right = config[0]["Extension_epoch_s"][1] if this_epoch < n_epochs - 1 else 0
        self.dark_area[0].setRect(borders[0] - left, top, left, bottom - top)
        self.dark_area[1].setRect(borders[1], top, right, bottom - top)
        for area in self.dark_area:
            area.setVisible(True)

    def adjust_time_axis(self, config, times):
        time_unit = config[0]["EEG_panel_time_unit"]
        # Ticks sit on the same grid as the recording start, but only the ones inside the
        # displayed window are built: counting from 0 made late epochs cost ever more.
        step = config[0]["Epoch_length_s"] / 5
        first = np.ceil(times[0] / step) * step
        tick_positions = np.round(np.arange(first, times[-1], step), 1)

        if time_unit == "Clock Time":
            start_s = parse_start_time(config[0].get("Recording_start_time", "00:00"))
            ticklabels = [
                (tick, format_clock_time(start_s + tick))
                for tick in tick_positions
            ]
        else:
            unit_format = self.x_unit_format[time_unit]
            ticklabels = [
                (tick, unit_format["format"].format(tick / unit_format["div"]))
                for tick in tick_positions
            ]

        self.axes.getAxis("bottom").setTicks([ticklabels])
        self.axes.setXRange(times[0], times[-1], padding=0)

    def divide_center_line(self, borders):
        center_time = (borders[0] + borders[1]) / 2
        if self._center_line is None:
            self._center_line = pg.InfiniteLine(
                pos=center_time,
                angle=90,
                pen=self.penCustomDash
            )
            self.axes.addItem(self._center_line)
        else:
            self._center_line.setPos(center_time)
