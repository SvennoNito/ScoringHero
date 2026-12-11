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
    """

    def __init__(self, starts, ends, borders, srate):
        self.starts = starts
        self.ends = ends
        self.borders = borders
        self.srate = srate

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
