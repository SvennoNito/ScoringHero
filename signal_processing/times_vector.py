import numpy as np


def times_vector(ui):
    npoints = ui.eeg_data.shape[1]
    srate = ui.config[0]["Sampling_rate_hz"]
    epolen = ui.config[0]["Epoch_length_s"]
    extend_l = ui.config[0]["Extension_epoch_s"][0]
    extend_r = ui.config[0]["Extension_epoch_s"][1]

    ui.times = turn_into_epochs(npoints, epolen, srate, extend_l, extend_r)


class EpochTimes:
    """The per-epoch sample ranges of a recording, as a sequence of
    (times, indices, border): the epoch's sample times in seconds, its sample indices
    (both including the display extension, clipped at the recording's ends), and its
    (start, end) in seconds without the extension.

    Entries are built on access: a multi-day recording has tens of thousands of
    epochs, and opening it must not materialise two arrays per epoch. `starts` and
    `ends` hold every epoch's extended sample range, so whole-recording analyses
    (spectrogram, epoch periodograms) can gather their epochs in one vectorised step.

    `view_zoom` stretches the window the *display* shows around its centre
    ([Ctrl]+wheel, see utilities.navigation). It is visualisation only: indexing and
    `starts`/`ends` ignore it, so no analysis sees a zoomed epoch.
    """

    def __init__(self, starts, ends, borders, srate):
        self.starts = starts
        self.ends = ends
        self.borders = borders
        self.srate = srate
        self.view_zoom = 1.0

    def __len__(self):
        return len(self.starts)

    def __getitem__(self, epoch):
        if isinstance(epoch, slice):
            return [self[i] for i in range(*epoch.indices(len(self)))]
        if epoch < 0:
            epoch += len(self)
        if not 0 <= epoch < len(self):
            raise IndexError(epoch)
        indices = np.arange(self.starts[epoch], self.ends[epoch])
        return indices / self.srate, indices, self.borders[epoch]

    def __iter__(self):
        return (self[i] for i in range(len(self)))

    def window(self, epoch, offset_s=0.0, zoom=1.0):
        """The epoch's window moved by `offset_s` seconds (continuous scrolling) and
        stretched by `zoom` around its centre. The shift itself stops at the recording's
        ends, so the window keeps its width instead of shrinking. The border stays where
        the epoch is, so the epoch borders move through the panel while scrolling."""
        start, end = int(self.starts[epoch]), int(self.ends[epoch])
        limit = int(self.ends[-1])
        shift = int(round(offset_s * self.srate))
        shift = min(max(shift, -start), limit - end)
        start, end = start + shift, end + shift
        if zoom != 1.0:
            grow = int(round((end - start) * zoom)) - (end - start)
            start = max(0, start - grow // 2)
            end = min(limit, end + grow - grow // 2)
            end = max(end, start + 1)
        indices = np.arange(start, end)
        return indices / self.srate, indices, self.borders[epoch]


def epoch_window(times_and_indices, epoch, offset_s=0.0):
    """(times, indices, border) shown for `epoch`, scrolled by `offset_s` seconds and
    stretched by the display's `view_zoom`."""
    zoom = getattr(times_and_indices, "view_zoom", 1.0)
    if not offset_s and zoom == 1.0:
        return times_and_indices[epoch]
    return times_and_indices.window(epoch, offset_s, zoom)


def turn_into_epochs(npoints, epolen, srate, extend_l, extend_r):
    """Epoch ranges of a recording of `npoints` samples (see EpochTimes)."""
    last = (npoints - 1) / srate
    num_epochs = int(np.floor(last + 1 / srate) / epolen)
    start_indices = np.arange(0, num_epochs) * epolen * srate
    end_indices = np.minimum(start_indices + epolen * srate, npoints)

    starts = np.maximum(start_indices - extend_l * srate, 0)
    ends = np.minimum(end_indices + extend_r * srate, int(np.floor(last * srate)))

    borders = list(zip(start_indices / srate, end_indices / srate))
    return EpochTimes(starts, ends, borders, srate)
