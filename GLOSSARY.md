# ScoringHero

Desktop tool for visually scoring sleep stages and events in EEG/PSG recordings.

## Language

### Signals

**Recording**:
A file or set of files opened for scoring; contains one or more signals.
_Avoid_: EEG file, dataset

**Signal**:
One data series stored in the recording file (EEG, EOG, EMG, accelerometer, ...). Signals may have different native sampling rates.
_Avoid_: trace, lead

**Channel**:
A displayed row on the signal panel; either a signal from the file or a derived channel. Identified by its channel name.

**Channel name**:
The name of a channel, unique within a recording; a channel cannot be renamed to a name another channel already has.

**Derived channel**:
A channel computed from other channels (e.g. re-referenced), not stored in the recording file. Starts with the channel settings of its source channel, under the source channel's name followed by `*` (`**`, ... if that name is taken).

**Overlay signal**:
A second recording with the same channels shown on top of the primary recording for comparison.
_Avoid_: overlay (alone; ambiguous with busy indicator)

**Displayed signal**:
A channel's signal as shown: re-referenced, filtered and polarity-flipped according to its channel settings. Derived from the recording, never stored in it.
_Avoid_: display data, processed signal

**Busy indicator**:
A visible notice that the app is working (importing or filtering) and that input is paused.
_Avoid_: overlay, spinner

**Welcome banner**:
The greeting printed in the console window when the app starts; thanks the user and points to the issue tracker for bug reports and feature requests.
_Avoid_: splash screen, startup message

### Display

**Scaling factor**:
Per-channel amplification of the trace on screen, in percent.
_Avoid_: gain, zoom

**Default scaling**:
The scaling factor given to channels of a newly opened recording, based on how many signals the file contains; a saved channel template entry for that channel name takes precedence.

**Channel settings**:
All per-channel settings of one channel in a recording: scaling factor, vertical shift, re-reference, filters, polarity flip and display options. Saved with the recording.
_Avoid_: channel config

**Channel template**:
Saved per-channel-name settings reused when opening new recordings.

**Vertical shift**:
Per-channel offset of the trace from its row position, in µV; may be negative.

**Navigation bar**:
The vertical icon bar on the left of the main window holding the jump buttons. Replaces the former horizontal toolbar.
_Avoid_: toolbar

**Epoch counter**:
The status-bar field at the bottom left showing the displayed epoch ("Epoch N / total"); click it to type an epoch number to jump to.
_Avoid_: epoch selection tool, epoch readout, epoch spinbox

**Jump button**:
A navigation bar button that moves to the next epoch or event of a given kind (unscored, uncertain, stage transition, event, human-scored, disagreement).

**Stage badge**:
Translucent coloured chip over the signal panel (initially centred; the user can drag it anywhere, and hide it in the Configuration) showing the stage of the displayed epoch ("Unscored" when it has none). When a comparison scoring disagrees it reads e.g. "N2 vs N3" with a red border. The status bar shows the stage as well.
_Avoid_: stage label, stage overlay

**Panel**:
One plot area of the main window: signal, spectrogram, hypnogram, rectangle power or time-frequency.
_Avoid_: widget, plot, view

**Screenshot**:
An image (PNG, JPEG, TIFF, BMP, WEBP) or vector file (SVG, PDF) of the whole main window or of one visible panel, saved from the Utilities menu. Not the scoring export.
_Avoid_: snapshot, figure export

**Position bar**:
The scroll bar under the signal panel: its range is the whole recording, its handle is the displayed window, and its value is the first displayed second. Dragging it scrolls the view continuously (left end: the first epoch, right end: the last); [Shift] + arrow key does the same in one-second steps, [Shift] + drag on the signal panel does it with the hand cursor.
_Avoid_: navigation bar (that is the icon bar on the left), navigation slider, time slider

**View offset**:
How far the signal panel is scrolled away from the epoch-aligned window, in seconds. Arrow keys and stage keys snap it back to zero before they navigate or score; the epoch counter, stage badge and epoch indicators follow the epoch in the middle of the panel while it is not zero.
_Avoid_: scroll position, pan

**View zoom**:
How much longer or shorter than the epoch (plus its extension) the signal panel draws, set with [Ctrl]+wheel. Visualisation only: the epoch grid, the scoring and every analysis keep the configured epoch length, and the next staging or arrow key snaps the window back to it, together with the view offset.
_Avoid_: epoch length (that is the configured one), time zoom

**Session clock**:
The clock in the right corner of the menu bar counting how long the open recording has been on screen (hh:mm:ss). Restarts with every imported recording.
_Avoid_: timer, stopwatch

**Aperiodic slope**:
The slope of the aperiodic (1/f) background of an epoch's power spectrum, computed with FLAT (the 2–24 Hz baseline slope). Shown [min max] scaled as the curve over the spectrogram panel, in the REM stage colour; the spectrogram's right axis carries its whole values in the same colour.
_Avoid_: exponent, 1/f slope

**Aperiodic baseline**:
The 1/f background spectrum FLAT fits to an epoch (NaN outside 0.3–45 Hz). Subtracting it in the spectrogram (configuration, Spectrogram tab) draws log10 power − log10 baseline, i.e. FLAT's flattened spectrum. Switching the subtraction on or off sets the colorbar limits to the 5th and 95th percentile of what is then drawn and writes them into the configuration; editing them afterwards works as usual.
_Avoid_: 1/f fit, trend

### Filtering

**Cutoff frequency**:
For high-pass and low-pass filters, the frequency at which the displayed signal is attenuated by 3 dB.
_Avoid_: corner frequency, stopband edge

**Notch frequency**:
The frequency the notch filter attenuates most.
_Avoid_: notch cutoff

**Filter order**:
How steeply a filter rolls off beyond its cutoff; higher is steeper.

### Events

**Event**:
A scored time span of a given type (e.g. arousal, artefact) shown on the signal panel and the hypnogram.
_Avoid_: annotation, label

**Event slot**:
One of 13 fixed event types (hotkeys F0–F12), identified by its position, never by its label. Each has a label (user-editable, need not be unique), a colour, and holds the events of that type. Slot 0 is the artefact slot: only events in slot 0 mark the epochs they cover as unclean; events in other slots are plain events.
_Avoid_: container, marker, annotation container

**Event epochs**:
The epochs an event overlaps. Derived from the event's time span and the epoch length; written next to the event in the scoring file and ignored on load.

### Scoring

**Autoscorer**:
Any automatic scoring method (GSSC, NIDRA, MT-KCD, MT-Spindle, YASA, SUMO, SEED).

**Event detector**:
An Autoscorer that produces events rather than stages (MT-KCD, MT-Spindle, YASA, SUMO, SEED).
_Avoid_: event scorer

**Primary scoring**:
The scoring of the recording that is being viewed and edited.
_Avoid_: you, my scoring, own scoring

**Comparison scoring**:
A second scoring of the same recording, loaded read-only to compare against the primary scoring. Labelled by its file name.
_Avoid_: you, reference scoring, ref

**Epoch**:
A fixed-length time slice of a recording that receives one stage.

**Stage**:
One of Wake, N1, N2, N3, REM or Inconclusive, assigned to an epoch. An epoch without a stage is unscored.

**Confidence**:
How certain an Autoscorer is of an epoch's stage, from 0 to 1. An epoch without a confidence (e.g. scored by hand) has none.

**Uncertain epoch**:
An epoch whose confidence is below 0.5. An epoch with no confidence is not uncertain.

**Human-scored epoch**:
An epoch whose stage was set by the user rather than by an Autoscorer.
_Avoid_: human epoch, manual epoch

**Stage transition**:
An epoch whose stage differs from the stage of the epoch before it; unscored counts as a stage.

**Hypnogram digit**:
The number a stage has on the hypnogram: Wake 1, N1 -1, N2 -2, N3 -3, REM 0, Inconclusive 2. Derived from the stage name, never stored in memory; written next to the stage in the scoring file and ignored on load. Not the same as a format's own stage codes (e.g. GSSC `4` = REM), which stay inside that format's loader and writer.
_Avoid_: digit (alone; ambiguous with format codes)

**Disagreement**:
An epoch where the primary scoring and the comparison scoring have different stages. Always computed from the current primary scoring.

**Scoring**:
The stage of every epoch of a recording; events are not part of it. The scoring file stores a scoring together with the events.

**Scoring file**:
The ScoringHero file holding a recording's scoring, events and provenance meta (which ScoringHero version saved it, and when), saved next to the recording as `<recording>.scoring.json`. A plain `<recording>.json` from older versions is still read as a scoring file if it is one; anything else of that name (e.g. a BIDS sidecar) is not a scoring file. A stage edit is written shortly after it is made (at most one write per 150 ms, so a held stage key does not rewrite the file between two epochs) and at the latest when the window closes.
_Avoid_: JSON file, scoring JSON, sidecar

### Releases

**Lite build**:
A downloadable ScoringHero build without the bundled Autoscorers GSSC and NIDRA. Available for Windows and macOS.
_Avoid_: standard build, basic build

**Full build**:
A downloadable ScoringHero build with GSSC and NIDRA bundled. Available for Windows only; on macOS the Autoscorers come from a source install.
_Avoid_: auto build, bundled build

**Asset rename (first release after this note)**: `scoringhero_windows.exe` used to mean the Lite build; it now means the **Full build** (`auto-scoringhero_windows.exe` renamed to `scoringhero_windows.exe`), and the former Lite asset is `scoringhero_windows-lite.exe`. macOS Lite assets gained a `-lite` suffix (`scoringhero_mac_arm64-lite`, `scoringhero_mac_x86_64-lite`). Mention this breaking rename in that release's notes: any existing direct link to `scoringhero_windows.exe` now silently downloads the ~290 MB Full build instead of the ~80 MB Lite one.
