"""Recursive filters that keep their state between blocks.

Each output sample depends on the one before it, which numpy cannot vectorise. Only that
step runs in a Python loop, over plain floats: those are several times faster there than
numpy scalars.
"""

from __future__ import annotations

import math

import numpy as np

Coefficient = float | np.ndarray


class Biquad:
    """Second-order filter.

    The five coefficients are all single numbers, or all arrays with one per sample.
    """

    def __init__(self) -> None:
        self._x1 = self._x2 = 0.0
        self._y1 = self._y2 = 0.0

    def process(
        self,
        samples: np.ndarray,
        b0: Coefficient,
        b1: Coefficient,
        b2: Coefficient,
        a1: Coefficient,
        a2: Coefficient,
    ) -> np.ndarray:
        """Filter a block and return it as float64."""
        history = np.empty(len(samples) + 2)
        history[0] = self._x2
        history[1] = self._x1
        history[2:] = samples
        feedforward = b0 * history[2:] + b1 * history[1:-1] + b2 * history[:-2]
        self._x2, self._x1 = float(history[-2]), float(history[-1])

        if isinstance(a1, np.ndarray) and isinstance(a2, np.ndarray):
            return self._feed_back_varying(feedforward, a1, a2)
        return self._feed_back(feedforward, float(a1), float(a2))

    def _feed_back(self, feedforward: np.ndarray, a1: float, a2: float) -> np.ndarray:
        y1, y2 = self._y1, self._y2
        filtered = []
        for value in feedforward.tolist():
            y0 = value - a1 * y1 - a2 * y2
            y2 = y1
            y1 = y0
            filtered.append(y0)
        self._y1, self._y2 = y1, y2
        return np.array(filtered)

    def _feed_back_varying(
        self, feedforward: np.ndarray, a1: np.ndarray, a2: np.ndarray
    ) -> np.ndarray:
        y1, y2 = self._y1, self._y2
        filtered = []
        for value, c1, c2 in zip(feedforward.tolist(), a1.tolist(), a2.tolist(), strict=True):
            y0 = value - c1 * y1 - c2 * y2
            y2 = y1
            y1 = y0
            filtered.append(y0)
        self._y1, self._y2 = y1, y2
        return np.array(filtered)


class OnePoleHighpass:
    """First-order filter that removes what stays below the cutoff."""

    def __init__(self, cutoff: float, sample_rate: int) -> None:
        rc = 1.0 / (2.0 * math.pi * cutoff)
        self._smoothing = rc / (rc + 1.0 / sample_rate)
        self._previous_input = 0.0
        self._state = 0.0

    def process(self, samples: np.ndarray) -> np.ndarray:
        """Filter a block and return it as float64."""
        state, previous, smoothing = self._state, self._previous_input, self._smoothing
        filtered = []
        for sample in samples.tolist():
            state = smoothing * (state + sample - previous)
            previous = sample
            filtered.append(state)
        self._state, self._previous_input = state, previous
        return np.array(filtered)


class OnePoleLowpass:
    """First-order filter that moves a fixed fraction of the way to each new sample."""

    def __init__(self, smoothing: float) -> None:
        self._smoothing = smoothing
        self._state = 0.0

    def process(self, samples: np.ndarray) -> np.ndarray:
        """Filter a block and return it as float64."""
        state, smoothing = self._state, self._smoothing
        filtered = []
        for sample in samples.tolist():
            state += smoothing * (sample - state)
            filtered.append(state)
        self._state = state
        return np.array(filtered)


def lowpass_coefficients(
    cutoff: Coefficient, resonance: float, sample_rate: int
) -> tuple[Coefficient, Coefficient, Coefficient, Coefficient, Coefficient]:
    """Biquad low-pass (b0, b1, b2, a1, a2) from the Audio EQ Cookbook.

    An array of cutoffs gives arrays of coefficients, a single cutoff single ones.
    """
    # Map resonance [0, 0.99] → Q [0.5, 10]
    q = 0.5 + resonance * 9.5
    w0 = 2.0 * math.pi * np.fmax(20.0, np.fmin(sample_rate * 0.499, cutoff)) / sample_rate
    alpha = np.sin(w0) / (2.0 * q)
    cos_w0 = np.cos(w0)
    a0 = 1.0 + alpha
    b1 = (1.0 - cos_w0) / a0
    b0 = b1 / 2.0
    return b0, b1, b0, -2.0 * cos_w0 / a0, (1.0 - alpha) / a0
