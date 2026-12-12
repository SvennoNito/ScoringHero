def sample_from_selection(window, converted_corner):
    """Sample indices and times of the displayed window inside the drawn rectangle."""
    times, indices, _ = window
    time_index = (converted_corner[0].x() <= times) & (times <= converted_corner[1].x())
    return indices[time_index], times[time_index]
