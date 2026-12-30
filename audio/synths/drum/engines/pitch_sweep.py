"""Pitch sweep engine — sine oscillator with frequency sweep + transient click.

Used by: kick, toms, congas. The sine sweeps from a high start frequency
down to a base frequency over sweep_time seconds. An optional noise click
adds a transient attack.
"""

from __future__ import annotations

import math

import numpy as np

from audio.synths.drum.engines import DrumEngine


class PitchSweepEngine(DrumEngine):
    """Sine oscillator with exponential pitch sweep and optional click transient."""

    def __init__(self, note: int, velocity: int, params: dict) -> None:
        super().__init__(note, velocity, params)
        sr = self.SAMPLE_RATE

        pitch_offset = self.p("pitch", 0.0)
        base_note = note + pitch_offset
        self._base_freq = 440.0 * (2.0 ** ((base_note - 69) / 12.0))

        self._sweep_range = self.p("sweep_range", 105.0)
        self._sweep_samples = max(1, int(self.p("sweep_time", 0.08) * sr))

        self._click_level = self.p("click", 0.5)
        self._click_samples = max(1, int(0.003 * sr))  # 3ms click

        self._decay_samples = max(1, int(self.p("decay", 0.3) * sr))

        self._phase = 0.0

    def render(self, frames: int) -> np.ndarray:
        indices, remaining = self._advance_decay(frames)

        sweep_left = 1.0 - np.minimum(1.0, indices / self._sweep_samples)
        freqs = self._base_freq + self._sweep_range * sweep_left**2
        phases = self._phase + np.add.accumulate(2.0 * math.pi * freqs / self.SAMPLE_RATE)
        if len(phases) > 0:
            self._phase = float(phases[-1]) % (2.0 * math.pi)
        sounding = np.sin(phases) * remaining**2

        clicks = np.count_nonzero(indices < self._click_samples) if self._click_level > 0 else 0
        if clicks > 0:
            click_env = 1.0 - indices[:clicks] / self._click_samples
            noise = np.random.random(clicks) * 2.0 - 1.0
            sounding[:clicks] += noise * click_env * self._click_level
        return self._to_block(sounding, frames)
