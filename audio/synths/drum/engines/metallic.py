"""Metallic noise engine — detuned square oscillators for hi-hats and cymbals.

Used by: closed hi-hat, open hi-hat, cymbal. Multiple square oscillators
at inharmonic frequency ratios are mixed together, then band-pass filtered.
"""

from __future__ import annotations

import math

import numpy as np

from audio.filters import Biquad
from audio.synths.drum.engines import DrumEngine
from audio.synths.drum.engines.square import SquareOscillator

# Inharmonic frequency ratios (approximate 808 hi-hat ratios)
_HH_RATIOS = [1.0, 1.4471, 1.7409, 1.9307, 2.5377, 2.7619]


class MetallicEngine(DrumEngine):
    """Multiple detuned square oscillators with band-pass filter."""

    def __init__(self, note: int, velocity: int, params: dict) -> None:
        super().__init__(note, velocity, params)
        sr = self.SAMPLE_RATE

        pitch_offset = self.p("pitch", 0.0)
        freq_base = self.p("freq_base", 400.0) * (2.0 ** (pitch_offset / 12.0))
        freq_spread = self.p("freq_spread", 1.5)
        num_oscs = int(self.p("num_oscs", 6))

        self._decay_samples = max(1, int(self.p("decay", 0.08) * sr))

        self._oscillators = [
            SquareOscillator(freq_base * (ratio * freq_spread), sr)
            for ratio in _HH_RATIOS[: max(0, num_oscs)]
        ]

        # Biquad band-pass filter
        bp_freq = self.p("bp_freq", 10000.0)
        bp_q = self.p("bp_q", 1.0)
        w0 = 2.0 * math.pi * min(bp_freq, sr * 0.499) / sr
        alpha = math.sin(w0) / (2.0 * max(0.1, bp_q))
        cos_w0 = math.cos(w0)
        a0 = 1.0 + alpha
        self._b0 = alpha / a0
        self._b1 = 0.0
        self._b2 = -alpha / a0
        self._a1 = (-2.0 * cos_w0) / a0
        self._a2 = (1.0 - alpha) / a0
        self._bandpass = Biquad()

    def render(self, frames: int) -> np.ndarray:
        _, remaining = self._advance_decay(frames)
        raw = np.zeros(len(remaining))
        for oscillator in self._oscillators:
            raw += oscillator.render(len(remaining))
        filtered = self._bandpass.process(raw, self._b0, self._b1, self._b2, self._a1, self._a2)
        return self._to_block(filtered * remaining**1.5, frames)
