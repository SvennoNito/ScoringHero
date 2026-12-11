from PySide6.QtWidgets import QWidget, QGraphicsRectItem
from PySide6.QtCore import Signal, Qt
from PySide6.QtGui import QFont, QColor, QBrush, QPen
import pyqtgraph as pg
import numpy as np
from utilities.clock_time_format import parse_start_time, format_clock_time
from utilities.format_amplitude import format_amplitude
from signal_processing import *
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
        self.axes.getViewBox().sigResized.connect(self._refresh_channel_labels)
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

    def _channel_pen(self, color_name, width):
        """Pen per (colour, width); rebuilding one per channel per epoch is wasted work."""
        key = (color_name, width)
        pen = self._pen_cache.get(key)
        if pen is None:
            pen = pg.mkPen(color=self.channelColorPalette[color_name], width=width)
            self._pen_cache[key] = pen
        return pen

    def _refresh_channel_labels(self):
        for pill in self.written_channel_labels:
            pill.refresh()

    def draw_events(self, events, this_epoch):
        """Show a box, positioned and coloured, for every event of `events` that overlaps
        the 0-based epoch; existing boxes are repositioned, recoloured and shown or hidden
        in place, new ones made only when more are needed than exist."""
        spans = events.events_in_epoch(this_epoch)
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

    def draw_signal(self, config, eeg_data, times_and_indices, this_epoch, eeg_data_overlay=None):
        # Indices of visible channels
        index_visible_chans = [
            counter for counter, info in enumerate(config[1]) if info["Display_on_screen"]
        ]
        numchans_visible = len(index_visible_chans)

        ## Extract times vector
        times = times_and_indices[this_epoch][0]
        index_times = times_and_indices[this_epoch][1]
        borders = times_and_indices[this_epoch][2]

        # Initiate list
        self.drawn_signals = []
        self.drawn_overlay_signals = []
        self.drawn_zerolines = []
        self.written_channel_labels  = []

        stack = config[0].get("Stack_channels", False)
        z_standardize = config[0].get("Robust_z_standardize", False)
        show_zero_lines = config[0].get("Show_zero_lines", True)
        show_amplitude_lines = config[0].get("Show_amplitude_lines", True)

        # Loop through channels
        self.axes.clear()
        self._center_line = None
        # axes.clear() detaches every item, including event_boxes reused in place by
        # draw_events (called after draw_signal on every redraw): re-add them so they
        # don't silently vanish from the signal panel.
        for box in self.event_boxes:
            self.axes.addItem(box)
        if numchans_visible == 0:
            return
        for chan_counter, visible_counter in enumerate(index_visible_chans):
            pen = pg.mkPen(
                color=self.channelColorPalette[config[1][visible_counter]["Channel_color"]],
                width=config[1][visible_counter]["Line_width"],
            )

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
                zero_line = pg.InfiniteLine(
                    angle=0,
                    pos=config[1][visible_counter]["Vertical_shift"] - chan_y_offset,
                    pen=self.pen_zeroline,
                )
                zero_line.setZValue(-10)
                self.axes.addItem(zero_line)
                self.drawn_zerolines.append(zero_line)

            # Plot EEG
            drawn_signal = self.axes.plot(
                times,
                self._standardize_or_scale(data, config, visible_counter, chan_y_offset, z_standardize),
                pen=pen,
            )
            self.drawn_signals.append(drawn_signal)

            # Plot overlay comparison signal on top of the same channel, if loaded
            if eeg_data_overlay is not None:
                overlay_data = eeg_data_overlay[visible_counter][index_times]
                drawn_overlay = self.axes.plot(
                    times,
                    self._standardize_or_scale(overlay_data, config, visible_counter, chan_y_offset, z_standardize),
                    pen=self._overlay_pen(config, visible_counter),
                )
                self.drawn_overlay_signals.append(drawn_overlay)

            # Amplitude lines
            if show_amplitude_lines:
                if z_standardize:
                    # Show lines at z = +3 and z = -3
                    for z_val in [3, -3]:
                        amplitude_line = pg.InfiniteLine(
                            angle=0,
                            pos=z_val * config[1][visible_counter]["Scaling_factor"] / 100
                            + config[1][visible_counter]["Vertical_shift"]
                            - chan_y_offset,
                            pen=self.pen_amplines,
                        )
                        self.axes.addItem(amplitude_line)
                else:
                    amplitude_line = pg.InfiniteLine(
                        angle=0,
                        pos=0
                        - chan_y_offset
                        + config[1][visible_counter]["Vertical_shift"]
                        + config[0]["Reference_amplitude_line_muV"] * config[1][visible_counter]["Scaling_factor"] / 100,
                        pen=self.pen_amplines,
                    )
                    self.axes.addItem(amplitude_line)
                    amplitude_line = pg.InfiniteLine(
                        angle=0,
                        pos=0
                        - chan_y_offset
                        + config[1][visible_counter]["Vertical_shift"]
                        - config[0]["Reference_amplitude_line_muV"] * config[1][visible_counter]["Scaling_factor"] / 100,
                        pen=self.pen_amplines,
                    )
                    self.axes.addItem(amplitude_line)

            # Add channel labels
            channel_label = ChannelPill(self.axes, config[1][visible_counter]["Channel_name"])
            channel_label.setPos(
                times[0],
                0 - chan_y_offset,
            )
            self.axes.addItem(channel_label, ignoreBounds=True)
            self.written_channel_labels.append(channel_label)

        # µV tick labels on left axis for the first visible channel
        left_axis = self.axes.getAxis("left")
        if z_standardize:
            sc0 = config[1][index_visible_chans[0]]["Scaling_factor"] / 100
            sh0 = config[1][index_visible_chans[0]]["Vertical_shift"]
            if show_amplitude_lines:
                left_axis.setTicks([[(sh0 + 3 * sc0, "+3"), (sh0, "0"), (sh0 - 3 * sc0, "-3")]])
            else:
                left_axis.setTicks([[(sh0, "0")]])
        else:
            vc0 = index_visible_chans[0]
            ref_amp = config[0]["Reference_amplitude_line_muV"]
            scaling = config[1][vc0]["Scaling_factor"]
            vshift  = config[1][vc0]["Vertical_shift"]
            base    = vshift
            if show_amplitude_lines:
                top_pos = base + ref_amp * scaling / 100
                bot_pos = base - ref_amp * scaling / 100
                ref_label = format_amplitude(ref_amp)
                left_axis.setTicks([[(top_pos, f"+{ref_label}"), (base, "0"), (bot_pos, f"-{ref_label}")]])
            else:
                left_axis.setTicks([[(base, "0")]])
        tick_font = QFont()
        tick_font.setPixelSize(10)
        left_axis.setTickFont(tick_font)
        left_axis.setStyle(tickTextOffset=2, tickLength=0)
        left_axis.setWidth(35)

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
        self.grid_item = None
        if show_vertical_grid:
            grid_item = pg.GridItem()
            grid_item.opts["tickSpacing"] = ([1], [])
            grid_item.grid_depth = max(len(s) for s in grid_item.opts["tickSpacing"])
            grid_item.picture = None
            grid_item.update()
            grid_item.setTextPen(self.transparent_numbers)
            self.axes.addItem(grid_item)
            self.grid_item = grid_item

        # Epoch border grid
        #grid_item = pg.GridItem()
        #grid_item.setTickSpacing(x=[borders[1] - borders[0]], y=[1])
        #grid_item.setTextPen(self.transparent_numbers)
        #grid_item.setPen(self.pen_border)
        #self.axes.addItem(grid_item)
        self.axes.showGrid(x=show_vertical_grid, y=False)     

        # Darker areas on both sides
        bottom, top     = self.axes.viewRange()[1]
        color           = QColor(0, 0, 0, 35)
        brush           = QBrush(color)    
        no_pen          = QPen(Qt.NoPen)    
        self.dark_area  = [ QGraphicsRectItem(times[0], top, config[0]["Extension_epoch_s"][0] if this_epoch > 0 else 0, bottom-top),
                            QGraphicsRectItem(borders[1], top, config[0]["Extension_epoch_s"][1] if this_epoch < len(times_and_indices)-1 else 0, bottom-top) ]
        for iarea in range(len(self.dark_area)):
            self.dark_area[iarea].setBrush(brush)
            self.dark_area[iarea].setPen(no_pen)
            self.axes.addItem(self.dark_area[iarea])

        # Show artefacts
        # self.changesMade.emit()

        # Rectangle shape text
        self.text_period = pg.TextItem(text="", color=(10, 100, 10), anchor=(0.1, 0.2))
        font = QFont()
        font.setPixelSize(12)
        self.text_period.setFont(font)
        self.axes.addItem(self.text_period)

        self.text_amplitude_box = pg.TextItem(text="", color=(10, 100, 10), anchor=(0.1, 0.9))
        font = QFont()
        font.setPixelSize(12)
        self.text_amplitude_box.setFont(font)
        self.text_amplitude_box.setRotation(270)        
        self.axes.addItem(self.text_amplitude_box)

        self.text_amplitude_signal = pg.TextItem(text="", color=(10, 100, 10), anchor=(0.1, 0.9))
        font = QFont()
        font.setPixelSize(12)
        self.text_amplitude_signal.setFont(font)
        self.axes.addItem(self.text_amplitude_signal)    

        # Thicker vertical line in the middle
        self.divide_center_line(borders)               

    def update_signal(self, config, eeg_data, times_and_indices, this_epoch, eeg_data_overlay=None):
        # Indices of visible channels
        index_visible_chans = [
            counter for counter, info in enumerate(config[1]) if info["Display_on_screen"]
        ]
        numchans_visible = len(index_visible_chans)

        # Extract times and indices
        times = times_and_indices[this_epoch][0]
        index_times = times_and_indices[this_epoch][1]
        borders = times_and_indices[this_epoch][2]

        # Thicker vertical line in the middle
        self.divide_center_line(borders)

        stack = config[0].get("Stack_channels", False)
        z_standardize = config[0].get("Robust_z_standardize", False)

        has_overlay = eeg_data_overlay is not None and len(self.drawn_overlay_signals) == numchans_visible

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
            self.drawn_signals[chan_counter].setData(
                times,
                self._standardize_or_scale(data, config, visible_counter, chan_y_offset, z_standardize),
                pen=pen,
            )

            # Update overlay comparison signal
            if has_overlay:
                overlay_data = eeg_data_overlay[visible_counter][index_times]
                self.drawn_overlay_signals[chan_counter].setData(
                    times,
                    self._standardize_or_scale(overlay_data, config, visible_counter, chan_y_offset, z_standardize),
                    pen=self._overlay_pen(config, visible_counter),
                )

            # Update position of label
            self.written_channel_labels[chan_counter].setPos(
                times[0],
                0 - chan_y_offset,
            )

        # Draw background and adjust axes
        self.adjust_time_axis(config, times)

        # Adjust dark areas
        bottom, top  = self.axes.viewRange()[1]
        self.dark_area[0].setRect(times[0], top, config[0]["Extension_epoch_s"][0] if this_epoch > 0 else 0, bottom-top)
        self.dark_area[1].setRect(borders[1], top, config[0]["Extension_epoch_s"][1] if this_epoch < len(times_and_indices)-1 else 0, bottom-top)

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
