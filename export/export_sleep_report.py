import os
import numpy as np
from datetime import datetime
from scoring_model.scoring import stage_digit
from scoring_model.statistics import sleep_statistics
from utilities.clock_time_format import parse_start_time, format_clock_time
from eeg.datatypes import resolve_scoring_path
from scoring_model.provenance import describe, read_meta
from PySide6.QtWidgets import (
    QFileDialog, QMessageBox, QDialog, QVBoxLayout, QHBoxLayout,
    QGroupBox, QCheckBox, QPushButton, QRadioButton, QButtonGroup, QLabel, QLineEdit,
    QListWidget, QListWidgetItem,
)
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl
import tempfile
import io

# Heavy plotting/PDF deps are imported on first report render, not at startup.
letter = inch = canvas = Image = plt = LinearSegmentedColormap = None


def _load_report_deps():
    global letter, inch, canvas, Image, plt, LinearSegmentedColormap
    if plt is not None:
        return
    from reportlab.lib.pagesizes import letter as _letter
    from reportlab.lib.units import inch as _inch
    from reportlab.pdfgen import canvas as _canvas
    from PIL import Image as _Image
    import matplotlib.pyplot as _plt
    from matplotlib.colors import LinearSegmentedColormap as _LSC

    letter, inch, canvas, Image, LinearSegmentedColormap = (
        _letter, _inch, _canvas, _Image, _LSC,
    )
    plt = _plt



class _ReportOptionsDialog(QDialog):
    def __init__(self, ui):
        super().__init__(ui)
        self._ui = ui
        self._preview_files = []
        self.setWindowTitle("Sleep Report Options")
        self.setMinimumWidth(320)

        layout = QVBoxLayout()
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        general_group = QGroupBox("General")
        general_layout = QVBoxLayout()
        name_row = QHBoxLayout()
        name_row.addWidget(QLabel("Name:"))
        self.le_filename = QLineEdit()
        self.le_filename.setText(os.path.basename(ui.filename) if ui.filename else "")
        name_row.addWidget(self.le_filename)
        general_layout.addLayout(name_row)
        self.cb_version = QCheckBox("ScoringHero version of the scoring file")
        self.cb_version.setChecked(True)
        general_layout.addWidget(self.cb_version)
        general_group.setLayout(general_layout)
        layout.addWidget(general_group)

        plots_group = QGroupBox("Plots")
        plots_layout = QVBoxLayout()

        self.cb_hypnogram = QCheckBox("Hypnogram")
        self.cb_hypnogram.setChecked(True)
        plots_layout.addWidget(self.cb_hypnogram)

        # Hypnogram style sub-options (indented)
        hyp_sub = QVBoxLayout()
        hyp_sub.setContentsMargins(20, 0, 0, 0)

        self.cb_hyp_line = QCheckBox("Show stage line")
        self.cb_hyp_line.setChecked(False)
        hyp_sub.addWidget(self.cb_hyp_line)

        color_row = QHBoxLayout()
        color_row.addWidget(QLabel("Color areas:"))
        self.rb_colors_all = QRadioButton("All stages")
        self.rb_colors_all.setChecked(True)
        self.rb_colors_rem = QRadioButton("REM only")
        self.rb_colors_none = QRadioButton("None")
        self._hyp_color_group = QButtonGroup(self)
        self._hyp_color_group.addButton(self.rb_colors_all)
        self._hyp_color_group.addButton(self.rb_colors_rem)
        self._hyp_color_group.addButton(self.rb_colors_none)
        color_row.addWidget(self.rb_colors_all)
        color_row.addWidget(self.rb_colors_rem)
        color_row.addWidget(self.rb_colors_none)
        hyp_sub.addLayout(color_row)

        plots_layout.addLayout(hyp_sub)

        self._hyp_style_widgets = [
            self.cb_hyp_line, self.rb_colors_all, self.rb_colors_rem, self.rb_colors_none,
        ]
        self.cb_hypnogram.toggled.connect(
            lambda checked: [w.setEnabled(checked) for w in self._hyp_style_widgets]
        )

        self.cb_spectrogram = QCheckBox("Spectrogram")
        self.cb_spectrogram.setChecked(True)
        plots_layout.addWidget(self.cb_spectrogram)

        plots_group.setLayout(plots_layout)
        layout.addWidget(plots_group)

        stats_group = QGroupBox("Sleep Statistics")
        stats_layout = QVBoxLayout()
        self.cb_sleep_stats = QCheckBox("Total Sleep Time, Recording Time, Efficiency")
        self.cb_sleep_stats.setChecked(True)
        self.cb_stage_distribution = QCheckBox("Sleep Stage Distribution")
        self.cb_stage_distribution.setChecked(True)
        self.cb_latencies = QCheckBox("Latencies")
        self.cb_latencies.setChecked(True)
        self.cb_awakenings = QCheckBox("Awakenings (N2/N3/REM → Wake)")
        self.cb_awakenings.setChecked(True)
        self.cb_arousals = QCheckBox("Arousals (N2/N3/REM → N1)")
        self.cb_arousals.setChecked(True)
        stats_layout.addWidget(self.cb_sleep_stats)
        stats_layout.addWidget(self.cb_stage_distribution)
        stats_layout.addWidget(self.cb_latencies)
        stats_layout.addWidget(self.cb_awakenings)
        stats_layout.addWidget(self.cb_arousals)
        stats_group.setLayout(stats_layout)
        layout.addWidget(stats_group)

        trace_group = QGroupBox("EEG Trace")
        trace_layout = QVBoxLayout()

        self.cb_trace = QCheckBox("Include EEG trace")
        self.cb_trace.setChecked(False)
        trace_layout.addWidget(self.cb_trace)

        trace_sub = QVBoxLayout()
        trace_sub.setContentsMargins(20, 0, 0, 0)

        epoch_row = QHBoxLayout()
        epoch_row.addWidget(QLabel("Epochs:"))
        self.le_trace_epochs = QLineEdit()
        default_epoch = str(ui.this_epoch + 1) if hasattr(ui, "this_epoch") else "1"
        self.le_trace_epochs.setText(default_epoch)
        self.le_trace_epochs.setPlaceholderText("e.g. 5  or  3-5  or  3,4,5")
        epoch_row.addWidget(self.le_trace_epochs)
        trace_sub.addLayout(epoch_row)

        trace_sub.addWidget(QLabel("Channels:"))
        self.lw_trace_channels = QListWidget()
        self.lw_trace_channels.setSelectionMode(QListWidget.MultiSelection)
        self.lw_trace_channels.setMaximumHeight(120)
        if hasattr(ui, "config") and len(ui.config) > 1:
            for i, ch_cfg in enumerate(ui.config[1]):
                item = QListWidgetItem(ch_cfg["Channel_name"])
                self.lw_trace_channels.addItem(item)
                item.setSelected(i == 0)
        trace_sub.addWidget(self.lw_trace_channels)

        trace_layout.addLayout(trace_sub)
        trace_group.setLayout(trace_layout)
        layout.addWidget(trace_group)

        self._trace_widgets = [self.le_trace_epochs, self.lw_trace_channels]
        self.cb_trace.toggled.connect(
            lambda checked: [w.setEnabled(checked) for w in self._trace_widgets]
        )
        for w in self._trace_widgets:
            w.setEnabled(False)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch(1)
        btn_preview = QPushButton("Preview")
        btn_preview.clicked.connect(self._show_preview)
        btn_ok = QPushButton("Generate Report")
        btn_ok.setDefault(True)
        btn_ok.clicked.connect(self.accept)
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_layout.addWidget(btn_preview)
        btn_layout.addWidget(btn_cancel)
        btn_layout.addWidget(btn_ok)
        layout.addLayout(btn_layout)

        self.setLayout(layout)

    def get_options(self):
        if self.rb_colors_rem.isChecked():
            hyp_colors = "rem"
        elif self.rb_colors_none.isChecked():
            hyp_colors = "none"
        else:
            hyp_colors = "all"

        max_epoch = self.lw_trace_channels.count() and getattr(self._ui, "numepo", 9999)
        try:
            trace_epochs = _parse_epochs(self.le_trace_epochs.text(), max_epoch)
        except Exception:
            trace_epochs = []

        trace_channels = [
            i for i in range(self.lw_trace_channels.count())
            if self.lw_trace_channels.item(i).isSelected()
        ]

        return {
            "filename": self.le_filename.text().strip(),
            "hypnogram": self.cb_hypnogram.isChecked(),
            "hyp_line": self.cb_hyp_line.isChecked(),
            "hyp_colors": hyp_colors,
            "spectrogram": self.cb_spectrogram.isChecked(),
            "show_version": self.cb_version.isChecked(),
            "hypnogram": self.cb_hypnogram.isChecked(),
            "stage_distribution": self.cb_stage_distribution.isChecked(),
            "latencies": self.cb_latencies.isChecked(),
            "awakenings": self.cb_awakenings.isChecked(),
            "arousals": self.cb_arousals.isChecked(),
            "trace": self.cb_trace.isChecked(),
            "trace_epochs": trace_epochs,
            "trace_channels": trace_channels,
        }

    def _show_preview(self):
        try:
            _load_report_deps()
            options = self.get_options()
            ui = self._ui
            hypnogram_img = _create_hypnogram(ui, options) if options["hypnogram"] else None
            spectrogram_img = _create_whole_night_spectrogram(ui) if options["spectrogram"] else None
            trace_img = _create_eeg_trace(ui, options) if options["trace"] else None
            any_stats = options["sleep_stats"] or options["stage_distribution"] or options["latencies"] or options["awakenings"] or options["arousals"]
            stats_text = _calculate_sleep_statistics(ui.scoring, options) if any_stats else None
            report_filename = options["filename"] or None

            tmp = tempfile.NamedTemporaryFile(suffix=".pdf", delete=False)
            tmp.close()
            self._preview_files.append(tmp.name)
            _create_pdf_report(tmp.name, hypnogram_img, spectrogram_img, trace_img, stats_text,
                               report_filename, _version_line(ui, options))
            QDesktopServices.openUrl(QUrl.fromLocalFile(tmp.name))
        except Exception as e:
            QMessageBox.critical(self, "Preview Error", f"Failed to generate preview:\n{str(e)}")

    def closeEvent(self, event):
        for path in self._preview_files:
            try:
                os.unlink(path)
            except Exception:
                pass
        super().closeEvent(event)


def update_export_menu_state(ui):
    """Enable/disable sleep report export based on scoring availability."""
    has_scores = any(stage is not None for stage in ui.scoring.stages())
    if hasattr(ui, "action_export_sleep_report"):
        ui.action_export_sleep_report.setEnabled(has_scores)


def export_sleep_report(ui):
    """Export a sleep report as PDF with hypnogram, spectrogram, and statistics."""
    _load_report_deps()
    if all(s is None for s in ui.scoring.stages()):
        QMessageBox.warning(ui, "No Scoring", "Please score some sleep stages first.")
        return

    dialog = _ReportOptionsDialog(ui)
    if dialog.exec() != QDialog.Accepted:
        return
    options = dialog.get_options()

    if ui.filename:
        initial_path = ui.filename + ".pdf"
    else:
        initial_path = os.path.join(
            os.path.expanduser("~"),
            f"sleep_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf",
        )
    filepath, _ = QFileDialog.getSaveFileName(
        ui,
        "Export Sleep Report",
        initial_path,
        "PDF Files (*.pdf)",
    )

    if not filepath:
        return

    try:
        hypnogram_img = _create_hypnogram(ui, options) if options["hypnogram"] else None
        spectrogram_img = _create_whole_night_spectrogram(ui) if options["spectrogram"] else None
        trace_img = _create_eeg_trace(ui, options) if options["trace"] else None

        any_stats = options["sleep_stats"] or options["stage_distribution"] or options["latencies"] or options["awakenings"] or options["arousals"]
        stats_text = _calculate_sleep_statistics(ui.scoring, options) if any_stats else None

        report_filename = options["filename"] or None
        _create_pdf_report(filepath, hypnogram_img, spectrogram_img, trace_img, stats_text,
                           report_filename, _version_line(ui, options))
        QMessageBox.information(ui, "Success", f"Sleep report saved to:\n{filepath}")
    except Exception as e:
        QMessageBox.critical(ui, "Error", f"Failed to generate report:\n{str(e)}")


def _version_line(ui, options):
    """Header line naming the ScoringHero version of the scoring file on disk, or None
    when the option is off. Read from the file, not from the running app: for a scoring
    not saved in this session the file is what the reader has."""
    if not options.get("show_version"):
        return None
    ui.flush_scoring()  # a stage edit's write may still be pending
    path = resolve_scoring_path(ui.filename) if ui.filename else None
    return describe(read_meta(path) if path else {})


_REPORT_FIG_SIZE = (12, 2.5)
_REPORT_DPI = 100
_PLOT_LEFT = 0.10
_PLOT_RIGHT = 0.87
_PLOT_BOTTOM = 0.22
_PLOT_TOP = 0.96
_CBAR_WIDTH = 0.025

# Exact RGB colours from signalWidget.channelColorPalette, normalised to [0,1]
_CH_COLORS = {
    "Black":   (0/255,   0/255,   0/255),
    "Blue":    (100/255, 149/255, 237/255),
    "Magenta": (233/255,  30/255,  99/255),
    "Green":   (0/255,  128/255,  64/255),
    "Orange":  (255/255, 140/255,   0/255),
    "Cyan":    (0/255,  200/255, 200/255),
}


def _create_hypnogram(ui, options):
    stages = [stage_digit(s) for s in ui.scoring.stages()]
    times = np.arange(0, ui.numepo) * ui.config[0]["Epoch_length_s"] / 3600
    epoch_length = ui.config[0]["Epoch_length_s"] / 3600

    stage_colors = {
        1: "#8bbf56",
        0: "#dc5050",
        -1: "#aabcce",
        -2: "#4f9fd8",
        -3: "#3b3fa8",
    }
    stage_y_positions = {1: 4, 0: 3, -1: 2, -2: 1, -3: 0}

    hyp_colors = options.get("hyp_colors", "all")
    show_line = options.get("hyp_line", True)

    fig, ax = plt.subplots(figsize=_REPORT_FIG_SIZE, dpi=_REPORT_DPI)

    for i, stage_value in enumerate(stages):
        if stage_value is None:
            continue
        if hyp_colors == "none":
            continue
        if hyp_colors == "rem" and stage_value != 0:
            continue
        color = stage_colors.get(stage_value, "#cccccc")
        y_pos = stage_y_positions.get(stage_value, 2)
        ax.barh(y_pos, epoch_length, left=times[i], height=0.7, color=color, edgecolor="none")

    if show_line:
        line_x, line_y = [], []
        for i, stage_value in enumerate(stages):
            if stage_value in stage_y_positions:
                line_x.append(times[i] + epoch_length / 2)
                line_y.append(stage_y_positions[stage_value])
        if line_x:
            ax.plot(line_x, line_y, color="black", linewidth=1.5, zorder=5)

    ax.set_ylim(-0.5, 4.5)
    ax.set_yticks([0, 1, 2, 3, 4])
    ax.set_yticklabels(["N3", "N2", "N1", "REM", "Wake"], fontsize=12)

    total_hours = ui.numepo * ui.config[0]["Epoch_length_s"] / 3600
    ax.set_xlim(0, total_hours)
    tick_positions = list(range(int(total_hours) + 1))
    use_clock_time = ui.config[0].get("EEG_panel_time_unit") == "Clock Time"
    if use_clock_time:
        start_s = parse_start_time(ui.config[0].get("Recording_start_time", "00:00"))
        ax.set_xlabel("Clock time", fontsize=11)
        ax.set_xticks(tick_positions)
        ax.set_xticklabels([format_clock_time(start_s + h * 3600) for h in tick_positions], fontsize=11)
    else:
        ax.set_xlabel("Time (0h = recording start)", fontsize=11)
        ax.set_xticks(tick_positions)
        ax.set_xticklabels([f"{h}h" for h in tick_positions], fontsize=11)
    ax.grid(axis="x", alpha=0.3)
    ax.set_axisbelow(True)
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)
    ax.set_title("Hypnogram", loc='left', fontsize=11, fontweight='bold', pad=4)

    fig.subplots_adjust(left=_PLOT_LEFT, right=_PLOT_RIGHT, bottom=_PLOT_BOTTOM, top=0.88)

    buf = io.BytesIO()
    plt.savefig(buf, format="png", dpi=_REPORT_DPI)
    buf.seek(0)
    img = Image.open(buf)
    img.load()
    buf.close()
    plt.close(fig)
    return img


def _create_whole_night_spectrogram(ui):
    colormap_path = os.path.join(ui.app_path, "spectral.txt")
    if not os.path.exists(colormap_path):
        raise FileNotFoundError(f"spectral.txt not found at {colormap_path}")

    rgb = np.loadtxt(colormap_path)
    cmap = LinearSegmentedColormap.from_list("spectral", rgb)

    power = np.log10(np.maximum(ui.power, 1e-30))
    freqs = ui.freqs
    power = np.clip(power, -1, 3)

    _spec_plot_top = 0.88
    fig = plt.figure(figsize=_REPORT_FIG_SIZE, dpi=_REPORT_DPI)
    ax_w = _PLOT_RIGHT - _PLOT_LEFT
    ax_h = _spec_plot_top - _PLOT_BOTTOM
    ax = fig.add_axes([_PLOT_LEFT, _PLOT_BOTTOM, ax_w, ax_h])
    cbar_ax = fig.add_axes([_PLOT_RIGHT + 0.015, _PLOT_BOTTOM, _CBAR_WIDTH, ax_h])

    n_epochs = ui.numepo
    times = np.arange(n_epochs) * ui.config[0]["Epoch_length_s"] / 3600
    im = ax.pcolormesh(times, freqs, power.T, cmap=cmap, shading="auto", vmin=-1, vmax=3)

    ax.set_ylabel("Frequency (Hz)", fontsize=11)
    ax.set_ylim(1, 30)

    total_hours = n_epochs * ui.config[0]["Epoch_length_s"] / 3600
    tick_positions = list(range(int(total_hours) + 1))
    use_clock_time = ui.config[0].get("EEG_panel_time_unit") == "Clock Time"
    if use_clock_time:
        start_s = parse_start_time(ui.config[0].get("Recording_start_time", "00:00"))
        ax.set_xlabel("Clock time", fontsize=11)
        ax.set_xticks(tick_positions)
        ax.set_xticklabels([format_clock_time(start_s + h * 3600) for h in tick_positions], fontsize=11)
    else:
        ax.set_xlabel("Time (0h = recording start)", fontsize=11)
        ax.set_xticks(tick_positions)
        ax.set_xticklabels([f"{h}h" for h in tick_positions], fontsize=11)
    ax.tick_params(axis="y", labelsize=11)

    cbar = plt.colorbar(im, cax=cbar_ax)
    cbar.set_label("Power (dB)", fontsize=10)

    spec_channel = ui.config[0].get("Channel_for_spectogram", "")
    ax.set_title(f"Spectrogram ({spec_channel})", loc='left', fontsize=11, fontweight='bold', pad=4)

    buf = io.BytesIO()
    plt.savefig(buf, format="png", dpi=_REPORT_DPI)
    buf.seek(0)
    img = Image.open(buf)
    img.load()
    buf.close()
    plt.close(fig)
    return img


def _calculate_sleep_statistics(scoring, options):
    """Report text from the Scoring statistics result; arousals are counted from the stage sequence."""
    st = sleep_statistics(scoring)
    counts = st.stage_counts
    epoch_min = scoring.epoch_length_s / 60
    scored = st.scored_epochs

    def stage_line(label, stage):
        minutes = counts[stage] * epoch_min
        pct = counts[stage] / scored * 100 if scored > 0 else 0
        return f"{label:<31}{minutes:.1f} min ({minutes / 60:.1f} h) - {pct:.1f}%"

    def latency_line(label, stage):
        value = st.latency_min[stage]
        return f"{label:<31}{value:.1f} min" if value is not None else f"{label:<31}N/A"

    tst_min, trt_min = st.total_sleep_min, st.total_recording_min
    lines = []

    if options["sleep_stats"]:
        lines += [
            "SLEEP STATISTICS",
            "-" * 50,
            f"Total Sleep Time (TST):        {tst_min:.1f} min ({tst_min/60:.1f} h)",
            f"Total Recording Time (TRT):    {trt_min:.1f} min ({trt_min/60:.1f} h)",
            f"Sleep Efficiency:              {st.efficiency:.1f}%",
        ]

    if options["stage_distribution"]:
        if lines:
            lines.append("")
        lines += [
            "SLEEP STAGE DISTRIBUTION",
            "-" * 50,
            stage_line("Wake:", "Wake"),
            stage_line("REM:", "REM"),
            stage_line("N1:", "N1"),
            stage_line("N2:", "N2"),
            stage_line("N3:", "N3"),
        ]

    if options["latencies"]:
        if lines:
            lines.append("")
        lines += [
            "LATENCIES",
            "-" * 50,
            latency_line("N2 latency:", "N2"),
            latency_line("N3 latency:", "N3"),
            latency_line("REM latency:", "REM"),
        ]

    if options["awakenings"]:
        awk = st.awakenings
        durations = st.awakening_durations_min
        avg_awk = f"{sum(durations) / len(durations):.1f} min" if durations else "N/A"

        if lines:
            lines.append("")
        lines += [
            "AWAKENINGS",
            "-" * 50,
            f"{'N3 -> Wake:':<31}{awk['N3']}",
            f"{'N2 -> Wake:':<31}{awk['N2']}",
            f"{'REM -> Wake:':<31}{awk['REM']}",
            f"{'Total:':<31}{sum(awk.values())}",
            f"{'Avg. duration:':<31}{avg_awk}",
        ]

    if options["arousals"]:
        scored_list = [s for s in scoring.stages() if s is not None]
        pairs = list(zip(scored_list, scored_list[1:]))
        n3_to_n1 = sum(1 for prev, cur in pairs if cur == "N1" and prev == "N3")
        n2_to_n1 = sum(1 for prev, cur in pairs if cur == "N1" and prev == "N2")
        rem_to_n1 = sum(1 for prev, cur in pairs if cur == "N1" and prev == "REM")
        total_arousals = n3_to_n1 + n2_to_n1 + rem_to_n1

        if lines:
            lines.append("")
        lines += [
            "AROUSALS WITH STAGE TRANSITIONS",
            "-" * 50,
            f"{'N3 -> N1:':<31}{n3_to_n1}",
            f"{'N2 -> N1:':<31}{n2_to_n1}",
            f"{'REM -> N1:':<31}{rem_to_n1}",
            f"{'Total:':<31}{total_arousals}",
        ]

    return "\n".join(lines)


def _parse_epochs(text, max_epoch):
    """Parse '5', '3-5', '3,4,5' or combinations into a sorted list of 1-indexed epoch numbers."""
    epochs = []
    for part in text.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            lo, hi = part.split("-", 1)
            epochs.extend(range(int(lo.strip()), int(hi.strip()) + 1))
        else:
            epochs.append(int(part))
    return sorted(set(ep for ep in epochs if 1 <= ep <= max_epoch))


def _create_eeg_trace(ui, options):
    """Create a stacked multichannel EEG trace for the selected epochs and channels."""
    epoch_numbers = options.get("trace_epochs", [])
    channel_indices = options.get("trace_channels", [])

    if not epoch_numbers or not channel_indices:
        return None

    srate = int(ui.config[0]["Sampling_rate_hz"])
    epoch_length_s = ui.config[0]["Epoch_length_s"]
    epoch_length_samples = int(epoch_length_s * srate)
    n_total_samples = ui.eeg_data_display.shape[1]

    # Concatenate raw signal segments for each epoch
    segments = []
    for ep_num in epoch_numbers:
        ep_idx = ep_num - 1
        start = ep_idx * epoch_length_samples
        end = min(start + epoch_length_samples, n_total_samples)
        segments.append(ui.eeg_data_display[:, start:end])
    signal = np.concatenate(segments, axis=1)

    n_samples = signal.shape[1]
    times_sec = np.arange(n_samples) / srate

    n_sel = len(channel_indices)
    spacing = 200  # µV between channel centres

    # Figure height scales with channel count; width fixed at 12 to match other plots
    fig_height = max(2.5, 1.0 + 0.65 * n_sel)
    # Absolute margins in inches → fractional for this figure height
    bottom_frac = 0.55 / fig_height
    top_frac = 1.0 - 0.35 / fig_height

    fig, ax = plt.subplots(figsize=(12, fig_height), dpi=_REPORT_DPI)

    # Top-to-bottom: first channel gets the highest offset
    channel_offsets = [(n_sel - 1 - plot_idx) * spacing for plot_idx in range(n_sel)]

    ref_amp_muV = ui.config[0].get("Reference_amplitude_line_muV", 100)

    # Per-channel scaled reference amplitude (what the dashed lines represent in plot units)
    scaled_refs = []
    for plot_idx, ch_idx in enumerate(channel_indices):
        ch_cfg = ui.config[1][ch_idx]
        ch_color = _CH_COLORS.get(ch_cfg["Channel_color"], (0, 0, 0))
        scale = ch_cfg["Scaling_factor"]
        offset = channel_offsets[plot_idx]
        scaled_ref = ref_amp_muV * scale / 100
        scaled_refs.append(scaled_ref)
        ax.plot(times_sec, signal[ch_idx] * scale / 100 + offset, color=ch_color, linewidth=0.7)

    # Left y-axis: channel names centred at each channel's 0 µV position
    ch_names = [ui.config[1][ch_idx]["Channel_name"] for ch_idx in channel_indices]
    ax.set_yticks(channel_offsets)
    ax.set_yticklabels(ch_names, fontsize=10)
    top_margin = scaled_refs[0] + 50
    bottom_margin = scaled_refs[-1] + 50
    ax.set_ylim(-bottom_margin, (n_sel - 1) * spacing + top_margin)

    # X-axis in seconds
    ax.set_xlabel("Time (s)", fontsize=11)
    ax.set_xlim(0, times_sec[-1] if len(times_sec) else 1)
    ax.tick_params(axis='x', labelsize=11)
    ax.grid(axis='x', alpha=0.3)
    ax.set_axisbelow(True)

    # Dashed reference lines scaled per channel
    for offset, scaled_ref in zip(channel_offsets, scaled_refs):
        ax.axhline(offset - scaled_ref, color='gray', linewidth=0.3, linestyle='--', alpha=0.4)
        ax.axhline(offset + scaled_ref, color='gray', linewidth=0.3, linestyle='--', alpha=0.4)

    # Right y-axis: ±ref_amp µV labels at the dashed lines of every channel, no zero
    ref_label = f'{ref_amp_muV:.0f}'
    all_ticks = []
    all_labels = []
    for offset, scaled_ref in zip(channel_offsets, scaled_refs):
        all_ticks.extend([offset + scaled_ref, offset - scaled_ref])
        all_labels.extend([f'+{ref_label} µV', f'-{ref_label} µV'])

    ax2 = ax.twinx()
    ax2.set_ylim(ax.get_ylim())
    ax2.set_yticks(all_ticks)
    ax2.set_yticklabels(all_labels, fontsize=9)

    # Title: derive sleep stage from first selected epoch
    stage_name = "Unscored"
    if epoch_numbers:
        stage_list = ui.scoring.stages()
        first_ep_idx = epoch_numbers[0] - 1
        if 0 <= first_ep_idx < len(stage_list):
            stage_name = stage_list[first_ep_idx] or stage_name
    ax.set_title(f"Example trace ({stage_name})", loc='left', fontsize=11, fontweight='bold', pad=4)

    fig.subplots_adjust(left=_PLOT_LEFT, right=_PLOT_RIGHT, bottom=bottom_frac, top=top_frac)

    buf = io.BytesIO()
    plt.savefig(buf, format="png", dpi=_REPORT_DPI)
    buf.seek(0)
    img = Image.open(buf)
    img.load()
    buf.close()
    plt.close(fig)
    return img


def _create_pdf_report(filepath, hypnogram_img, spectrogram_img, trace_img, stats_text,
                       report_filename=None, version_line=None):
    page_width, page_height = letter
    c = canvas.Canvas(filepath, pagesize=letter)

    left_x = 0.5 * inch
    bottom_margin = 0.5 * inch
    plot_width = page_width - 2 * left_x  # 7.5 inch for letter with 0.5 inch margins
    plot_height = plot_width * _REPORT_FIG_SIZE[1] / _REPORT_FIG_SIZE[0]

    current_y = page_height - 0.75 * inch

    def new_page():
        nonlocal current_y
        c.showPage()
        current_y = page_height - bottom_margin

    tmp_files = []
    hypno_path = spec_path = trace_path = None

    try:
        if hypnogram_img is not None:
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
                hypnogram_img.save(f.name)
                hypno_path = f.name
                tmp_files.append(f.name)

        if spectrogram_img is not None:
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
                spectrogram_img.save(f.name)
                spec_path = f.name
                tmp_files.append(f.name)

        if trace_img is not None:
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
                trace_img.save(f.name)
                trace_path = f.name
                tmp_files.append(f.name)

        c.setFont("Helvetica-Bold", 16)
        c.drawString(left_x, page_height - 0.55 * inch, "Sleep Report")

        if report_filename:
            c.setFont("Helvetica", 10)
            c.drawString(left_x, current_y, report_filename)
            current_y -= 0.25 * inch
        if version_line:
            c.setFont("Helvetica", 8)
            c.drawString(left_x, current_y, version_line)
            current_y -= 0.2 * inch

        current_y -= 0.1 * inch

        if hypno_path:
            if current_y - plot_height < bottom_margin:
                new_page()
            img_y = current_y - plot_height
            c.drawImage(hypno_path, left_x, img_y, width=plot_width, height=plot_height)
            current_y = img_y - 0.15 * inch

        if spec_path:
            if current_y - plot_height < bottom_margin:
                new_page()
            img_y = current_y - plot_height
            c.drawImage(spec_path, left_x, img_y, width=plot_width, height=plot_height)
            current_y = img_y - 0.15 * inch

        if trace_path:
            trace_height = plot_width * (trace_img.height / trace_img.width)
            if current_y - trace_height < bottom_margin:
                new_page()
            img_y = current_y - trace_height
            c.drawImage(trace_path, left_x, img_y, width=plot_width, height=trace_height)
            current_y = img_y - 0.15 * inch

        if stats_text:
            c.setFont("Courier", 9)
            text_y = current_y - 0.25 * inch
            for line in stats_text.split("\n"):
                if text_y < bottom_margin:
                    new_page()
                    c.setFont("Courier", 9)
                    text_y = current_y
                c.drawString(left_x, text_y, line)
                text_y -= 0.12 * inch

        c.save()
    finally:
        for path in tmp_files:
            try:
                os.unlink(path)
            except Exception:
                pass
