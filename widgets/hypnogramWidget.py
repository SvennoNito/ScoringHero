from style.plot_style import soften_axes
from style.roles import set_role
from PySide6.QtWidgets import QLabel, QWidget
from PySide6.QtCore import QEvent, Signal, Qt
from scipy.signal import medfilt
import pyqtgraph as pg
import numpy as np
from utilities.clock_time_format import parse_start_time, format_clock_time
from signal_processing import *
from scoring_model.scoring import disagreements
from scoring_model.events import N_SLOTS

SWA_COLOR = (0, 0, 0, 100)
SLOPE_COLOR = (0, 90, 170, 90)

INFO_TEXT = (
    "<b>Hypnogram</b><br>"
    "<i>The scored night and two background curves</i><br>"
    "Stage steps: Wake, REM, N1\u2013N3 per epoch; coloured bars at the top mark events, "
    "the vertical line the displayed epoch. A deep purple overlay shows epochs where an "
    "imported comparison scoring disagrees.<br>"
    "<span style='color:rgb(90,90,90);'>Grey curve</span>: slow-wave activity "
    "(0.5\u20134 Hz power per epoch), smoothed by the SWA slider, scaled [min max].<br>"
    "<span style='color:rgb(0,90,170);'>Blue curve</span>: aperiodic slope (FLAT, "
    "2\u201324 Hz) per epoch, scaled [min max]: lower (further down) means a steeper "
    "background, as in deep sleep.<br>"
    "Both curves use the spectrogram channel; click anywhere to jump to that epoch."
)

COMPARISON_COLOR = (75, 0, 130)  # deep purple (indigo), dark enough to read on white
COMPARISON_TITLE = (
    '<span style="color:black;">Primary scoring</span>'
    '<span style="color:black;"> | </span>'
    '<span style="color:rgb(75,0,130);">Comparison scoring</span>'
)


def _hypnogram_digits(scoring):
    return np.array([scoring.hypnogram_digit(e) for e in range(len(scoring))])


def _scaled_into_stage_range(values):
    """[min max] scaling of a background curve into the hypnogram's stage range: the
    lowest value sits at the bottom of the stage axis, the highest at Wake. A flat curve
    ends up at the bottom."""
    low, high = np.nanmin(values), np.nanmax(values)
    span = high - low
    return 5 * (values - low) / span - 4 if span > 0 else np.full_like(values, -4.0)


class HypnogramWidget(QWidget):
    changesMade = Signal()

    def __init__(self, centralWidget):
        super().__init__()

        # Plot axes
        self.axes = pg.PlotWidget(centralWidget)
        soften_axes(self.axes)
        self.axes.setObjectName("HypnogramWidget")
        self.axes.setBackground((0, 0, 0, 0))
        self.axes.setLabel("left", "Stage")
        self.axes.setMouseEnabled(x=False, y=False)

        # Colors
        self.colors = {
            -4: "#bf5656",
            -3: "#3b3fa8",
            -2: "#4f9fd8",
            -1: "#aabcce",
            0: "#dc5050",
            1: "#8bbf56",
            2: "#000000",
        }

        # Y axis
        self.axes.setYRange(-4, 2, padding=0)
        self.axes.getAxis("left").setTicks(
            [
                [
                    (-4.5, "N4"),
                    (-3.5, "N3"),
                    (-2.5, "N2"),
                    (-1.5, "N1"),
                    (-0.5, "REM"),
                    (0.5, "Wake"),
                    (1.5, "Event"),
                ]
            ]
        )
        self.kernel = 100
        self.comparison_items = []
        self.event_items = []
        self.times = np.zeros(0)
        # Created on the first draw and refilled afterwards
        self.stage_items = {}
        self.epoch_indicator_line = None
        self.swa_item = None
        self.slope_item = None

        # Info icon in the top-right corner (same control as the periodogram's)
        self.info = QLabel("\u24d8", self.axes)
        set_role(self.info, "info")
        self.info.setToolTip(INFO_TEXT)
        self.info.setToolTipDuration(0)
        self.info.setCursor(Qt.WhatsThisCursor)
        self.info.setStyleSheet("background: transparent;")
        self.info.adjustSize()
        self.axes.installEventFilter(self)
        self._place_info()

    def _place_info(self):
        self.info.move(self.axes.width() - self.info.width() - 6, 4)
        self.info.raise_()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Resize:
            self._place_info()
        return False

    def draw_hypnogram(self, ui):
        """Redraw for the current scoring and epoch grid. The stage traces, the SWA
        trace and the epoch indicator are made once and refilled on later draws, so a
        configuration change does not rebuild the whole panel."""
        self.times = np.arange(0, ui.numepo) * ui.config[0]["Epoch_length_s"] / 3600
        times = np.repeat(self.times, 2)
        if not self.stage_items:
            for stage, color in self.colors.items():
                item = pg.PlotDataItem(pen=pg.mkPen(color=color, width=1))
                self.axes.addItem(item)
                self.stage_items[stage] = item
        stages = _hypnogram_digits(ui.scoring)
        for stage, item in self.stage_items.items():
            data = np.full(ui.numepo, np.nan)
            data[stages == stage] = stage
            item.setData(times, np.concatenate(np.column_stack((data, data - 1))))

        # Draw events
        self.update_events(ui)

        # Axis limits
        self.axes.setXRange(times[0], times[-1], padding=0)

        # Epoch indicator line
        if self.epoch_indicator_line is None:
            self.epoch_indicator_line = pg.InfiniteLine(
                pos=self.times[0], angle=90, pen=pg.mkPen(color="k", width=1.5)
            )
            self.axes.addItem(self.epoch_indicator_line)
        else:
            self.epoch_indicator_line.setPos(self.times[0])

        # X axis ticks
        self._update_time_ticks(ui)

        # Draw comparison overlay (disagreement epochs in deep purple) and its legend title
        self._redraw_comparison_overlay(ui)
        self.axes.setTitle(COMPARISON_TITLE if ui.scoring_comparison is not None else None)

        # Draw SWA
        self.draw_swa_in_time(ui.swa)

        # Draw the aperiodic slope behind the stages
        self.draw_slope_in_time(getattr(ui, "slope", None))

    def draw_events(self, ui):
        times = np.repeat(self.times, 2)
        for slot in range(N_SLOTS):
            epochs = sorted(ui.events.covered_epochs(slot))
            if epochs:
                data = np.zeros(ui.numepo)
                data[:] = np.nan
                data[epochs] = 2
                data = np.concatenate(np.column_stack((data, data - 1)))
                pen = pg.mkPen(color=ui.events.colour(slot)[0:3], width=2)
                item = pg.PlotDataItem(times, data, pen=pen)
                self.axes.addItem(item)
                self.event_items.append(item)

    def update_events(self, ui):
        for item in self.event_items:
            self.axes.removeItem(item)
        self.event_items = []
        self.draw_events(ui)

    def _update_time_ticks(self, ui):
        max_hour = int(self.times[-1])
        if max_hour < 1:
            self.axes.getAxis("bottom").setTicks([])
            return
        time_unit = ui.config[0].get("EEG_panel_time_unit", "Seconds")
        if time_unit == "Clock Time":
            start_s = parse_start_time(ui.config[0].get("Recording_start_time", "00:00"))
            hour_ticks = [(h, format_clock_time(start_s + h * 3600)) for h in range(1, max_hour + 1)]
        else:
            hour_ticks = [(h, f"{h}h") for h in range(1, max_hour + 1)]
        self.axes.getAxis("bottom").setTicks([hour_ticks])

    def update_time_axis(self, ui):
        self._update_time_ticks(ui)

    def _draw_comparison_overlay(self, ui):
        """Overlay disagreement epochs in deep purple, showing the comparison scoring's stage."""
        disagreeing = disagreements(ui.scoring, ui.scoring_comparison)
        if not disagreeing:
            return

        times = np.repeat(self.times, 2)
        comparison_digits = _hypnogram_digits(ui.scoring_comparison)

        # Collect (epoch, digit) pairs for disagreement epochs that have a digit
        ep_digit_pairs = [
            (ep, comparison_digits[ep])
            for ep in disagreeing
            if ep < len(comparison_digits) and comparison_digits[ep] is not None
        ]
        if not ep_digit_pairs:
            return

        unique_vals = set(digit for _, digit in ep_digit_pairs)
        pen = pg.mkPen(color=COMPARISON_COLOR, width=3)

        for stage_val in unique_vals:
            data = np.full(ui.numepo, np.nan)
            for ep, digit in ep_digit_pairs:
                if digit == stage_val:
                    data[ep] = stage_val
            data = np.concatenate(np.column_stack((data, data - 1)))
            item = pg.PlotDataItem(times, data, pen=pen)
            self.axes.addItem(item)
            self.comparison_items.append(item)





    def draw_swa_in_time(self, SWA):
        if self.swa_item is None:
            self.swa_item = pg.PlotDataItem(
                pen=pg.mkPen(color=SWA_COLOR),
                width=2,
                style=Qt.DotLine,
            )
            self.axes.addItem(self.swa_item)
        self.scale_swa(SWA, self.kernel)

    def draw_slope_in_time(self, slope):
        """Aperiodic slope per epoch, [min max] scaled into the stage range. It needs no
        slider: the slope has no extreme values that would flatten the curve."""
        if self.slope_item is None:
            self.slope_item = pg.PlotDataItem(pen=pg.mkPen(color=SLOPE_COLOR, width=1))
            self.axes.addItem(self.slope_item)
        if slope is None or len(slope) != len(self.times) or np.all(np.isnan(slope)):
            self.slope_item.setData([], [])
            return
        self.slope_item.setData(self.times, _scaled_into_stage_range(np.asarray(slope, dtype=float)))

    def scale_swa(self, SWA, kernel):
        SWA = self.median_filter(SWA, kernel)
        self.kernel = kernel
        self.swa_item.setData(self.times, _scaled_into_stage_range(SWA))

    def above_thresh_to_nan(self, SWA, kernel):
        threshold = np.nanpercentile(SWA, kernel)
        copySWA   = SWA.copy() 
        copySWA[copySWA > threshold] = np.nan
        return copySWA        

    def median_filter(self, SWA, kernel):
        kernel = self.make_even(kernel)
        SWA = medfilt(SWA, 101 - kernel)
        #SWA = -5 * SWA + 1
        return SWA
    
    def make_even(self, number):
        return number if number % 2 == 0 else number + 1


    def update_hypnogram(self, ui):
        stages = _hypnogram_digits(ui.scoring)
        times = np.repeat(self.times, 2)
        for stage, item in self.stage_items.items():
            data = np.zeros(ui.numepo)
            data[:] = np.nan
            data[stages == stage] = stage
            data = np.concatenate(np.column_stack((data, data - 1)))
            item.setData(times, data)
        self._redraw_comparison_overlay(ui)

    def _redraw_comparison_overlay(self, ui):
        for item in self.comparison_items:
            self.axes.removeItem(item)
        self.comparison_items = []
        if ui.scoring_comparison is not None:
            self._draw_comparison_overlay(ui)

    def update_epoch_indicator(self, this_epoch):
        self.epoch_indicator_line.setPos(self.times[this_epoch])

    def coordinates_upon_mousclick(self, event, epolen):
        if self.axes.sceneBoundingRect().contains(event.scenePos()):
            mouse_coordinates = self.axes.plotItem.vb.mapSceneToView(event.scenePos())
            this_epoch = np.round(mouse_coordinates.x() / epolen * 3600).astype(int)
            return this_epoch
