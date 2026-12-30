"""Reading a recorded sample at fractional positions."""

from __future__ import annotations

import numpy as np


def playhead_positions(playhead: float, increment: float, count: int) -> np.ndarray:
    """Return `count` positions from `playhead` on, `increment` apart.

    Added up one by one, so that splitting a sound into different block sizes gives the
    same positions, and so the same last sample.
    """
    steps = np.full(count, increment)
    steps[0] = playhead
    return np.add.accumulate(steps)


def read_interpolated(samples: np.ndarray, positions: np.ndarray, last_index: int) -> np.ndarray:
    """Read `samples` at each position, interpolating towards at most `last_index`."""
    indices = positions.astype(np.intp)
    current = samples[indices]
    following = samples[np.minimum(indices + 1, last_index)]
    return current + (positions - indices) * (following - current)
