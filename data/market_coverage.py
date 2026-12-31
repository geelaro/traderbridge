"""Find uncovered daily intervals without treating exchange holidays as missing data."""
import numpy as np
import pandas as pd


def uncovered(dates, start, end, calendar=None, *, allow_tail_lag=False):
    """Return holes between sorted, in-range cache dates, including both edges."""
    first, last = np.datetime64(start, "D"), np.datetime64(end, "D")
    if first > last:
        return []
    days = pd.DatetimeIndex(dates).to_numpy(dtype="datetime64[D]")
    # Sentinel dates make a missing prefix, suffix or empty cache a normal gap.
    edges = np.concatenate(([first - 1], days, [last + 1]))
    positions = np.flatnonzero(np.diff(edges) > np.timedelta64(1, "D"))
    if not len(positions):
        return []
    left, right = edges[positions] + 1, edges[positions + 1] - 1
    # Without exchange coverage preserve the previous long-gap heuristic.
    needed = (positions == 0) | (positions == len(days)) | (right - left >= np.timedelta64(6, "D"))
    if calendar is not None:
        sessions = calendar.sessions.to_numpy(dtype="datetime64[D]")
        if len(sessions):
            covered = (left >= sessions[0]) & (right <= sessions[-1])
            has_session = sessions.searchsorted(left) < sessions.searchsorted(right, side="right")
            needed[covered] = has_session[covered]
    elif allow_tail_lag and len(days) and positions[-1] == len(days):
        weekday = pd.Timestamp(last).weekday()
        allowed = 3 if weekday == 0 else 2 if weekday >= 5 else 1
        needed[-1] = last - days[-1] > np.timedelta64(allowed, "D")
    return [(str(a), str(b)) for a, b in zip(left[needed], right[needed])]
