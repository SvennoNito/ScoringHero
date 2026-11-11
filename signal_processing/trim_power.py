

def trim_power(power, freqs, lower_limit, upper_limit):
    """Power/freqs restricted to [lower_limit, upper_limit]. If the signal's Nyquist
    frequency is below lower_limit (e.g. a 1 Hz signal against the default 4-45 Hz
    periodogram limits), that range selects nothing: fall back to the signal's full
    available frequency range instead of returning an empty array."""
    mask = (freqs >= lower_limit) & (freqs <= upper_limit)
    if not mask.any():
        return power, freqs
    return power[mask], freqs[mask]
