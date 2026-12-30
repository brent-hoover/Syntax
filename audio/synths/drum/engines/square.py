"""Square oscillator shared by the metallic drum engines."""

from __future__ import annotations

import math

import numpy as np


class SquareOscillator:
    """Naive square wave: the sign of a sine."""

    def __init__(self, freq: float, sample_rate: int) -> None:
        self._phase = 0.0
        self._phase_inc = 2.0 * math.pi * freq / sample_rate

    def render(self, frames: int) -> np.ndarray:
        """Return `frames` samples of 1.0 and -1.0.

        The phase is added up one sample at a time on purpose. At some pitches (600 Hz at
        48 kHz, a default hi-hat oscillator) an edge falls exactly on a sample, and rounding
        decides its side. Multiplying by the sample index instead would move those edges.
        """
        phase, phase_inc = self._phase, self._phase_inc
        phases = []
        for _ in range(frames):
            phases.append(phase)
            phase += phase_inc
            if phase > 2.0 * math.pi:
                phase -= 2.0 * math.pi
        self._phase = phase
        return np.where(np.sin(np.array(phases)) >= 0.0, 1.0, -1.0)
