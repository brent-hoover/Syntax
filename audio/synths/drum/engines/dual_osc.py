"""Dual oscillator engine — two detuned square waves for metallic tones.

Used by: cowbell. Two square oscillators at fixed frequency ratios
produce a characteristic metallic "ding" sound.
"""

from __future__ import annotations

import numpy as np

from audio.filters import OnePoleHighpass
from audio.synths.drum.engines import DrumEngine
from audio.synths.drum.engines.square import SquareOscillator


class DualOscEngine(DrumEngine):
    """Two square oscillators mixed together."""

    def __init__(self, note: int, velocity: int, params: dict) -> None:
        super().__init__(note, velocity, params)
        sr = self.SAMPLE_RATE

        pitch_offset = self.p("pitch", 0.0)
        pitch_mult = 2.0 ** (pitch_offset / 12.0)
        self._osc1 = SquareOscillator(self.p("freq1", 560.0) * pitch_mult, sr)
        self._osc2 = SquareOscillator(self.p("freq2", 845.0) * pitch_mult, sr)
        self._mix = self.p("mix", 0.5)
        self._decay_samples = max(1, int(self.p("decay", 0.3) * sr))

        # Remove low-end rumble
        self._highpass = OnePoleHighpass(500.0, sr)

    def render(self, frames: int) -> np.ndarray:
        _, remaining = self._advance_decay(frames)
        count = len(remaining)
        raw = (1.0 - self._mix) * self._osc1.render(count) + self._mix * self._osc2.render(count)
        return self._to_block(self._highpass.process(raw) * remaining**1.5, frames)
