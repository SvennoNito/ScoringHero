"""The samples of every epoch (and of every window inside it) as one array.

On the usual grid - epochs evenly spaced, windows evenly spaced inside them - this is
a plain strided view of the signal, so the samples are not copied here at all; the
one copy they need happens inside the Welch call that consumes them. Anything else
(epochs of differing length, a clipped edge) falls back to gathering them.
"""

import numpy as np


def epoch_blocks(signal, starts, n_windows, window_step, nperseg):
    """(len(starts), n_windows, nperseg) samples: window w of epoch e starts at
    signal[starts[e] + w * window_step]."""
    starts = np.asarray(starts)
    required = (n_windows - 1) * window_step + nperseg
    steps = np.diff(starts)
    uniform = len(starts) > 1 and np.all(steps == steps[0])
    inside = len(starts) > 0 and starts[0] >= 0 and starts[-1] + required <= signal.shape[0]
    if uniform and inside and signal.flags["C_CONTIGUOUS"]:
        item = signal.itemsize
        return np.lib.stride_tricks.as_strided(
            signal[starts[0]:],
            shape=(len(starts), n_windows, nperseg),
            strides=(int(steps[0]) * item, int(window_step) * item, item),
            writeable=False,
        )
    offsets = np.arange(n_windows)[:, None] * window_step + np.arange(nperseg)
    return signal[starts[:, None, None] + offsets]
